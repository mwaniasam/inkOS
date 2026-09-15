# inkOS

inkOS is an end-to-end Print Management Information System (MIS) and Web-to-Print (W2P) automation engine. It is designed to replace manual operational workflows in high-volume campus print shops and cyber cafes. 

The system provides intelligent rules-based estimation, automated document pre-flighting, outbound logistics notifications, and a conversational WhatsApp storefront.

## Core Features

*   **Headless Web-to-Print Storefront**: A Node.js WhatsApp bot handles all customer interactions 24/7. It accepts PDF and image files, parses natural language printing instructions, and returns exact pricing instantly.
*   **Intelligent Estimation Engine**: A Python backend utilizes PyMuPDF to pre-flight documents. It calculates precise colour ratios per page, ensuring accurate billing without manual intervention.
*   **Web CRM & Analytics Dashboard**: A Flask-based web application providing real-time data visualization of revenue, order volume, and a Kanban board for dispatch and production routing.
*   **Integrated Logistics**: Native WhatsApp Location parsing captures exact GPS coordinates. The system automatically triggers outbound WhatsApp notifications to customers when their order is dispatched for delivery.
*   **Local AI Integration**: Utilizes Ollama to run local Large Language Models (LLMs) for zero-marginal-cost CV generation and formatting services.

## Architecture

The system is decoupled into three primary components:

1.  **Bot Layer (Node.js)**: Runs the Baileys library to interface with the WhatsApp Business API. It handles incoming media, authenticates users, and hosts a local Express API for outbound logistics notifications.
2.  **Pricing & AI Core (Python)**: The single source of truth for all business logic, document pre-flighting, and AI integration. It interfaces with the SQLite database to track orders.
3.  **Operations Dashboard (Flask)**: The administrative interface used by shop operators to track KPIs, visualize trends using Chart.js, and dispatch orders to riders.

## Installation and Setup

### Prerequisites
*   Node.js v18 or higher
*   Python 3.10 or higher
*   Ollama (for local AI features)
*   CUPS (Common UNIX Printing System) development headers

### Initialization

1.  **Database Setup**:
    ```bash
    mkdir -p data
    source ~/master_env_setup/master_env/bin/activate
    python3 core/db.py
    ```

2.  **Start the Bot Engine**:
    ```bash
    cd bot
    npm install
    node whatsapp.js
    ```
    Scan the generated QR code with the business WhatsApp device to authenticate the session.

3.  **Launch the CRM Dashboard**:
    ```bash
    source ~/master_env_setup/master_env/bin/activate
    python3 web.py
    ```
    Access the dashboard at `http://localhost:5000`.

## Business Configuration

All pricing, delivery zones, and capacity constraints are managed centrally in `config.yaml`. The system reads this configuration dynamically. Modifying this file immediately updates the estimation engine without requiring a system restart.

## Version Control

This repository is maintained under strict version control. All changes to production logic must pass the internal test suite before deployment.
