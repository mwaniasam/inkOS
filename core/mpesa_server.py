"""
M-Pesa Daraja C2B Server

Receives validation and confirmation callbacks from Safaricom.
Runs independently of the WhatsApp bot.
"""

from flask import Flask, request, jsonify
from pathlib import Path
import sys

# Add parent dir to path so we can import core modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.db import Database
from core.models import OrderStatus

app = Flask(__name__)
db = Database()

@app.route('/validation', methods=['POST'])
def validation():
    """Safaricom checks this before deducting money."""
    data = request.json
    print("Validation request:", data)
    
    # We always accept, since students pay via Till/Paybill manually.
    # In a full implementation you would verify the amount against the BillRefNumber.
    return jsonify({
        "ResultCode": 0,
        "ResultDesc": "Accepted"
    })

@app.route('/confirmation', methods=['POST'])
def confirmation():
    """Safaricom calls this after money is successfully deducted."""
    data = request.json
    print("Confirmation received:", data)
    
    # Extract details
    amount = data.get('TransAmount')
    receipt = data.get('TransID')
    phone = data.get('MSISDN')
    bill_ref = data.get('BillRefNumber', '')
    
    # bill_ref is typically the order ID if they followed instructions
    try:
        if bill_ref.startswith('#'):
            order_id = int(bill_ref[1:])
        else:
            order_id = int(bill_ref)
            
        # Mark order as PAID
        db.set_status(order_id, OrderStatus.PAID)
        print(f"Order #{order_id} marked as PAID via M-Pesa receipt {receipt}.")
        
    except Exception as e:
        print("Could not match BillRefNumber to an order:", e)
    
    return jsonify({
        "ResultCode": 0,
        "ResultDesc": "Success"
    })

if __name__ == '__main__':
    print("Starting M-Pesa Callback Server on port 5000...")
    print("Use ngrok to expose this to Safaricom: ngrok http 5000")
    app.run(port=5000, debug=True)
