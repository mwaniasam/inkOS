import os
import csv
import io
import logging
from flask import Flask, render_template, jsonify, request, Response
from core.db import Database
from core.models import OrderStatus
from core.notifier import notify_customer

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

app = Flask(__name__)
db = Database()

@app.route("/")
def index():
    try:
        return render_template("index.html")
    except Exception as e:
        logger.error(f"Error rendering index: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/api/stats")
def stats():
    try:
        with db.conn() as c:
            today_rev = c.execute("SELECT sum(revenue) FROM orders WHERE date(created_at) = date('now')").fetchone()[0] or 0
            total_orders = c.execute("SELECT count(*) FROM orders").fetchone()[0] or 0
            
            # Simple daily trend for the chart
            trend = c.execute("""
                SELECT date(created_at) as d, sum(revenue) as r 
                FROM orders 
                GROUP BY date(created_at) 
                ORDER BY d DESC LIMIT 7
            """).fetchall()

            active_queue = c.execute("SELECT count(*) FROM orders WHERE status != 'delivered'").fetchone()[0] or 0
            avg_order_value = c.execute("SELECT avg(revenue) FROM orders").fetchone()[0] or 0

        return jsonify({
            "today_revenue": float(today_rev),
            "total_orders": int(total_orders),
            "trend": [{"date": row["d"], "revenue": float(row["r"])} for row in reversed(trend)],
            "active_queue": int(active_queue),
            "avg_order_value": float(avg_order_value)
        })
    except Exception as e:
        logger.error(f"Error fetching stats: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/api/stats/peak-hours")
def peak_hours():
    try:
        with db.conn() as c:
            # Hourly breakdown of order counts for the current week
            query = """
                SELECT strftime('%H', created_at) as hour, count(*) as count
                FROM orders
                WHERE created_at >= datetime('now', '-7 days')
                GROUP BY hour
                ORDER BY hour ASC
            """
            rows = c.execute(query).fetchall()
            
            # Handle potentially null hours or fill all 24 hours if needed,
            # but returning just the found hours is sufficient.
            data = [{"hour": row["hour"], "count": row["count"]} for row in rows if row["hour"] is not None]
            return jsonify(data)
    except Exception as e:
        logger.error(f"Error fetching peak hours: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/api/customers")
def get_customers():
    try:
        with db.conn() as c:
            # The instructions specify getting order_count and total_spent from the customers table.
            # Assuming these columns exist in the customers table.
            query = "SELECT * FROM customers"
            rows = c.execute(query).fetchall()
            return jsonify([dict(r) for r in rows])
    except Exception as e:
        logger.error(f"Error fetching customers: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/api/orders")
def get_orders():
    try:
        return jsonify(db.queue())
    except Exception as e:
        logger.error(f"Error fetching orders queue: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/api/orders/<int:order_id>")
def get_order(order_id):
    try:
        order = db.get_order(order_id)
        if not order:
            return jsonify({"error": "Order not found"}), 404
        return jsonify(dict(order))
    except Exception as e:
        logger.error(f"Error fetching order {order_id}: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/api/orders/<int:order_id>/status", methods=["POST"])
def update_status(order_id):
    try:
        data = request.json
        if not data or "status" not in data:
            return jsonify({"error": "Missing 'status' in payload"}), 400

        new_status = data.get("status")
        
        try:
            target_status = OrderStatus(new_status)
        except ValueError:
            return jsonify({"error": f"Invalid status: {new_status}"}), 400

        order = db.get_order(order_id)
        if not order:
            return jsonify({"error": "Order not found"}), 404

        # Update the status
        db.set_status(order_id, target_status)

        # Notify customer if status transitions to specific states
        phone = order.get("customer_phone")
        
        if new_status == OrderStatus.OUT_FOR_DELIVERY.value:
            if phone:
                loc_link = f"https://www.google.com/maps?q={order['lat']},{order['lng']}" if order.get("lat") else ""
                msg = f"🚚 *Delivery Update*\n\nYour order #{order_id} is out for delivery! Our rider is on the way."
                if loc_link:
                    msg += f"\n\nRider is heading to your dropped pin: {loc_link}"
                notify_customer(phone, msg)
                
        elif new_status == OrderStatus.DELIVERED.value:
            if phone:
                notify_customer(phone, f"✅ Your order #{order_id} has been delivered. Thank you for using inklessHQ!")

        logger.info(f"Updated order #{order_id} to {new_status}")
        return jsonify({"ok": True})
    except Exception as e:
        logger.error(f"Error updating order {order_id} status: {e}")
        return jsonify({"error": "Internal server error"}), 500

@app.route("/api/export/csv")
def export_csv():
    try:
        with db.conn() as c:
            orders = c.execute("SELECT * FROM orders").fetchall()
            if not orders:
                return jsonify({"error": "No orders to export"}), 404
            
            si = io.StringIO()
            cw = csv.writer(si)
            
            headers = orders[0].keys()
            cw.writerow(headers)
            
            for row in orders:
                cw.writerow([row[col] for col in headers])
            
            output = si.getvalue()
            
            return Response(
                output,
                mimetype="text/csv",
                headers={"Content-Disposition": "attachment;filename=orders_export.csv"}
            )
    except Exception as e:
        logger.error(f"Error exporting CSV: {e}")
        return jsonify({"error": "Internal server error"}), 500

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
