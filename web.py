import os
from flask import Flask, render_template, jsonify, request
from core.db import Database
from core.models import OrderStatus
from core.notifier import notify_customer

app = Flask(__name__)
db = Database()

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/stats")
def stats():
    # Gather basic stats for the dashboard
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
        
    return jsonify({
        "today_revenue": today_rev,
        "total_orders": total_orders,
        "trend": [{"date": row["d"], "revenue": row["r"]} for row in reversed(trend)]
    })

@app.route("/api/orders")
def get_orders():
    return jsonify(db.queue())

@app.route("/api/orders/<int:order_id>/status", methods=["POST"])
def update_status(order_id):
    data = request.json
    new_status = data.get("status")
    
    if new_status == "out_for_delivery":
        db.set_status(order_id, OrderStatus.OUT_FOR_DELIVERY)
        order = db.get_order(order_id)
        if order:
            phone = order["customer_phone"]
            loc_link = f"https://www.google.com/maps?q={order['lat']},{order['lng']}" if order.get("lat") else ""
            msg = f"🚚 *Delivery Update*\n\nYour order #{order_id} is out for delivery! Our rider is on the way."
            if loc_link:
                msg += f"\n\nRider is heading to your dropped pin: {loc_link}"
            notify_customer(phone, msg)
            
    elif new_status == "delivered":
        db.set_status(order_id, OrderStatus.DELIVERED)
        order = db.get_order(order_id)
        if order:
            notify_customer(order["customer_phone"], f"✅ Your order #{order_id} has been delivered. Thank you for using inklessHQ!")
            
    elif new_status == "printing":
        db.set_status(order_id, OrderStatus.PRINTING)
    
    return jsonify({"ok": True})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
