import requests

def notify_customer(phone: str, message: str) -> bool:
    """
    Sends an outbound WhatsApp message to the customer by calling the 
    Express API running inside the Node.js bot (port 3000).
    """
    try:
        url = "http://localhost:3000/api/send"
        payload = {"phone": phone, "text": message}
        headers = {"Content-Type": "application/json"}
        resp = requests.post(url, json=payload, headers=headers, timeout=5)
        return resp.status_code == 200
    except Exception as e:
        print(f"Failed to send WhatsApp notification: {e}")
        return False
