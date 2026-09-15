/**
 * WhatsApp auto-quote bot.
 *
 * A student sends a PDF. Within seconds they have an exact price, a breakdown
 * of which pages are colour, a turnaround time and a payment prompt. At 2am,
 * on a Sunday, while you are asleep.
 *
 * No competitor near JKUAT does this. It is the single feature that will get
 * you talked about in class groups.
 *
 * Setup:
 *   cd bot && npm install
 *   node whatsapp.js
 *   Scan the QR code with WhatsApp on the business phone. Once only, the
 *   session is saved to ./auth and survives restarts.
 *
 * Architecture note: the bot does no pricing itself. It shells out to the
 * Python quoter. One pricing engine, used by the bot, the CLI and any future
 * web front end. Change config.yaml and everything updates at once.
 */

const {
  default: makeWASocket,
  DisconnectReason,
  useMultiFileAuthState,
  downloadMediaMessage,
} = require('@whiskeysockets/baileys');
const { Boom } = require('@hapi/boom');
const P = require('pino');
const fs = require('fs');
const path = require('path');
const { execFile } = require('child_process');
const qrcode = require('qrcode-terminal');
const express = require('express');
const cors = require('cors');
const bodyParser = require('body-parser');

const ROOT = path.resolve(__dirname, '..');
const INCOMING = path.join(ROOT, 'data', 'incoming');
const PYTHON = process.env.PYTHON_BIN || 'python3';

fs.mkdirSync(INCOMING, { recursive: true });

// In-memory session per chat. Small enough to keep in RAM, and losing it on
// restart is harmless because the student just resends the file.
const sessions = new Map();

function session(jid) {
  if (!sessions.has(jid)) {
    sessions.set(jid, { lastFile: null, lastQuote: null, name: '', greeted: false, flow: null });
  }
  return sessions.get(jid);
}

/** Call the Python quoter. Everything price-related lives on that side. */
function callPython(args) {
  return new Promise((resolve, reject) => {
    execFile(
      PYTHON,
      [path.join(ROOT, 'quote_cli.py'), ...args],
      { cwd: ROOT, maxBuffer: 1024 * 1024 * 10, timeout: 120000 },
      (err, stdout, stderr) => {
        if (err) return reject(new Error(stderr || err.message));
        try {
          resolve(JSON.parse(stdout));
        } catch (e) {
          reject(new Error('Bad JSON from quoter: ' + stdout.slice(0, 300)));
        }
      }
    );
  });
}

const SUPPORTED = ['.pdf', '.docx', '.doc', '.pptx', '.png', '.jpg', '.jpeg', '.txt'];

async function start() {
  const { state, saveCreds } = await useMultiFileAuthState(path.join(__dirname, 'auth'));

  const sock = makeWASocket({
    auth: state,
    logger: P({ level: 'silent' }),
    printQRInTerminal: false,
    markOnlineOnConnect: false, // stay invisible, do not show "online" all night
  });

  sock.ev.on('creds.update', saveCreds);

  let apiStarted = false;

  sock.ev.on('connection.update', ({ connection, lastDisconnect, qr }) => {
    if (qr) {
      qrcode.generate(qr, { small: true });
    }
    if (connection === 'close') {
      const code = new Boom(lastDisconnect?.error)?.output?.statusCode;
      const retry = code !== DisconnectReason.loggedOut;
      console.log('Connection closed.', retry ? 'Reconnecting...' : 'Logged out, delete ./auth and rescan.');
      if (retry) setTimeout(start, 3000);
    } else if (connection === 'open') {
      console.log('Bot online. Ready for orders.');
      
      if (!apiStarted) {
        apiStarted = true;
        const app = express();
        app.use(cors());
        app.use(bodyParser.json());
        
        app.post('/api/send', async (req, res) => {
          const { phone, text } = req.body;
          if (!phone || !text) return res.status(400).json({ error: 'Missing phone or text' });
          try {
            await sock.sendMessage(`${phone}@s.whatsapp.net`, { text });
            res.json({ ok: true });
          } catch (e) {
            res.status(500).json({ error: e.message });
          }
        });
        
        app.listen(3000, () => console.log('Outbound API listening on port 3000'));
      }
    }
  });

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    if (type !== 'notify') return;

    for (const msg of messages) {
      if (!msg.message || msg.key.fromMe) continue;

      const jid = msg.key.remoteJid;
      if (jid.endsWith('@g.us')) continue; // ignore group chats, DMs only

      const s = session(jid);
      s.name = msg.pushName || s.name;
      const phone = jid.split('@')[0];

      try {
        await handle(sock, msg, jid, phone, s);
      } catch (err) {
        console.error('handler error:', err.message);
        await sock.sendMessage(jid, {
          text: 'Something went wrong on my side. Send that again, or call me directly.',
        });
      }
    }
  });
}

async function handle(sock, msg, jid, phone, s) {
  const m = msg.message;
  const doc = m.documentMessage || m.documentWithCaptionMessage?.message?.documentMessage;
  const img = m.imageMessage;
  const loc = m.locationMessage;
  const text = (m.conversation || m.extendedTextMessage?.text || doc?.caption || img?.caption || '')
    .trim();

  // ---------------- location ----------------
  if (loc) {
    const result = await callPython([
      'location', 
      '--phone', phone, 
      '--lat', String(loc.degreesLatitude), 
      '--lng', String(loc.degreesLongitude)
    ]);
    await sock.sendMessage(jid, { text: result.message });
    return;
  }

  // ---------------- files ----------------
  if (doc || img) {
    const filename = doc?.fileName || `photo_${Date.now()}.jpg`;
    const ext = path.extname(filename).toLowerCase() || '.jpg';

    if (!SUPPORTED.includes(ext)) {
      await sock.sendMessage(jid, {
        text: `I cannot read ${ext} files. Send a PDF, Word document or a photo.`,
      });
      return;
    }

    await sock.sendPresenceUpdate('composing', jid);

    const buffer = await downloadMediaMessage(msg, 'buffer', {});
    const safe = `${phone}_${Date.now()}_${filename.replace(/[^\w.\-]/g, '_')}`;
    const saved = path.join(INCOMING, safe);
    fs.writeFileSync(saved, buffer);

    s.lastFile = saved;

    if (s.flow === 'passport') {
      const result = await callPython(['passport_process', saved, '--phone', phone, '--name', s.name || '']);
      if (result.ok && result.file) {
        await sock.sendMessage(jid, { 
          image: { url: path.join(ROOT, result.file) },
          caption: result.message
        });
      } else {
        await sock.sendMessage(jid, { text: result.error || result.message || 'Error processing passport photo. Please try again or send CANCEL.' });
      }
      s.flow = null;
      return;
    }

    const opts = parseOptions(text);
    const result = await callPython([
      'quote', saved,
      '--copies', String(opts.copies),
      '--binding', opts.binding || '',
      '--zone', opts.zone,
      ...(opts.duplex ? ['--duplex'] : []),
      ...(opts.mono ? ['--mono'] : []),
      '--name', s.name || '',
    ]);

    s.lastQuote = result;
    await sock.sendMessage(jid, { text: result.message });
    console.log(`Quoted ${phone}: ${result.total} (${result.pages}pp) in ${result.elapsed_ms}ms`);
    return;
  }

  if (s.flow === 'cv' && /1\./.test(text)) {
      const result = await callPython(['cv_generate', '--phone', phone, '--name', s.name || '', '--filename', text]);
      if (result.ok && result.file) {
          await sock.sendMessage(jid, {
              document: { url: path.join(ROOT, result.file) },
              fileName: path.basename(result.file),
              mimetype: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
              caption: result.message
          });
      } else {
          await sock.sendMessage(jid, { text: result.message || 'Error generating CV.' });
      }
      s.flow = null;
      return;
  }

  if (!text) return;
  const upper = text.toUpperCase();

  // ---------------- commands ----------------
  if (/^(HI|HELLO|HEY|NIAJE|SASA|MAMBO|START)\b/.test(upper) && !s.greeted) {
    s.greeted = true;
    const r = await callPython(['welcome']);
    await sock.sendMessage(jid, { text: r.message });
    return;
  }

  if (/^(PRICE|PRICES|BEI|PRICELIST|HOW MUCH)\b/.test(upper)) {
    const r = await callPython(['prices']);
    await sock.sendMessage(jid, { text: r.message });
    return;
  }

  if (/^(BLACK|MONO|BW)\b/.test(upper) && s.lastFile) {
    const r = await callPython(['quote', s.lastFile, '--mono', '--name', s.name || '']);
    s.lastQuote = r;
    await sock.sendMessage(jid, { text: r.message });
    return;
  }

  if (/^DUPLEX\b/.test(upper) && s.lastFile) {
    const r = await callPython(['quote', s.lastFile, '--duplex', '--name', s.name || '']);
    s.lastQuote = r;
    await sock.sendMessage(jid, { text: r.message });
    return;
  }

  if (/^(YES|CONFIRM|SAWA|POA|OK|PROCEED)\b/.test(upper)) {
    if (!s.lastQuote) {
      await sock.sendMessage(jid, { text: 'Send me the file first and I will quote it.' });
      return;
    }
    const r = await callPython([
      'confirm',
      '--phone', phone,
      '--name', s.name || '',
      '--filename', path.basename(s.lastFile || ''),
      '--pages', String(s.lastQuote.pages || 0),
      '--revenue', String(s.lastQuote.total || 0),
      '--cost', String(s.lastQuote.cost || 0),
    ]);
    await sock.sendMessage(jid, { text: r.message });
    console.log(`ORDER #${r.order_id} from ${phone}: ${s.lastQuote.total}`);
    return;
  }

  if (/^(STATUS|ORDER|IKO WAPI)\b/.test(upper)) {
    const r = await callPython(['status', '--phone', phone]);
    await sock.sendMessage(jid, { text: r.message });
    return;
  }

  if (/^(CV|RESUME|COVER LETTER)\b/.test(upper)) {
    s.flow = 'cv';
    const r = await callPython(['cv_intake']);
    await sock.sendMessage(jid, { text: r.message });
    return;
  }

  if (/^(PASSPORT|PHOTOS?)\b/.test(upper)) {
    s.flow = 'passport';
    const r = await callPython(['passport_help']);
    await sock.sendMessage(jid, { text: r.message });
    return;
  }
  
  if (/^(CYBER|KRA|ECITIZEN|HELB|NTSA|SERVICES?)\b/.test(upper)) {
    const r = await callPython(['cyber_intake']);
    await sock.sendMessage(jid, { text: r.message });
    return;
  }

  // ---------------- fallback ----------------
  // Deliberately does not try to be clever. It nudges to the one action that
  // makes money: send the file.
  await sock.sendMessage(jid, {
    text:
      'Send me your file (PDF, Word or photo) and I will give you an exact price in a few seconds.\n\n' +
      '*PRICE* for the price list\n' +
      '*STATUS* to check your order\n' +
      '*CV* for CV help\n\n' +
      'Or just tell me what you need and I will reply personally.',
  });
}

/**
 * Read printing options out of a plain-language caption.
 * Students write "40 copies spiral bound deliver to hostel" and expect it
 * to work. It does.
 */
function parseOptions(text) {
  const t = (text || '').toLowerCase();
  const opts = { copies: 1, binding: null, duplex: false, mono: false, zone: 'collect' };

  const copies = t.match(/(\d+)\s*(copies|copy|cps|prints)/);
  if (copies) opts.copies = Math.min(parseInt(copies[1], 10), 500);

  if (/\bspiral|bind|bound\b/.test(t)) opts.binding = 'spiral';
  if (/\bthermal|glue\b/.test(t)) opts.binding = 'thermal';
  if (/double.?sided|duplex|both sides|back to back/.test(t)) opts.duplex = true;
  if (/black.?and.?white|all black|no colou?r|mono/.test(t)) opts.mono = true;

  if (/hostel|hall|room/.test(t)) opts.zone = 'hostels';
  else if (/gachororo/.test(t)) opts.zone = 'gachororo';
  else if (/juja|deliver|delivery/.test(t)) opts.zone = 'juja';

  return opts;
}

start().catch((e) => console.error('Fatal:', e));
