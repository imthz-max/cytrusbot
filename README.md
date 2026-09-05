# CytrusBot 🍊

*Automated research, signal generation and paper‑trading for Indian equity markets.*

## Table of Contents
- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Installation](#installation)
- [Configuration](#configuration)
- [Running the Bot](#running-the-bot)
- [Scheduler & Notifications](#scheduler--notifications)
- [Testing](#testing)
- [Contributing](#contributing)
- [License](#license)

## Overview
CytrusBot is a Python‑based end‑to‑end pipeline that:
1. Scrapes market data (ET RSS feeds, price data via yfinance & CoinGecko).
2. Runs an NLP pipeline to enrich news.
3. Generates trading signals.
4. Applies risk‑management.
5. Executes a paper‑trading engine (or live broker integration).
6. Sends Telegram notifications for important events (trade opens/closes, errors, daily digest).

The project follows a **phase‑based** design (Phase 1‑7) that makes it easy to extend or replace individual components.

## Features
- **Modular architecture** – each phase lives in its own package (`scrapers`, `nlp`, `signals`, `executor`, `bot`).
- **Scheduler** – `schedule` library runs each phase at configurable intervals.
- **Robust error handling** – all scheduler job wrappers catch exceptions and forward them to `bot.notifier.notify_error` (Telegram alert).
- **Automatic Telegram alerts** – bot startup, trade events, daily digest, and any job failures.
- **Paper‑trader** – safe default; real‑broker adapters are provided in `broker/`.
- **Extensive test suite** – dry‑run and phase‑specific unit tests.
- **CI workflow** – GitHub Actions (`.github/workflows/ci.yml`).

## Architecture
```
cytrusbot/
├─ bot/                # Telegram bot & notifier utilities
├─ broker/             # Broker abstractions (Binance, Zerodha, mock)
├─ config.py           # Global configuration & environment handling
├─ db/                 # SQLite DB models and helpers
├─ executor/           # Execution engine & paper/live traders
├─ nlp/                # News‑NLP pipeline
├─ scrapers/           # Market data scrapers (RSS, price fetcher)
├─ signals/            # Signal generation & risk manager
├─ tests/              # Test suite (dry‑run, phase tests)
├─ utils/              # Helper utilities (logger, time utils)
└─ main.py             # Entry point – boot, schedule, and loop
```

## Installation
```bash
# Clone the repository (if you haven't already)
git clone https://github.com/imthz-max/cytrusbot.git
cd cytrusbot

# Create the Python virtual environment (the repo already ships one for macOS)
python3 -m venv cytrusenv
source cytrusenv/bin/activate

# Upgrade pip and install dependencies
pip install --upgrade pip
pip install -r requirements.txt
```
> **Note:** The repository contains a `.gitignore` that excludes the virtual environment, `.env` files, logs, and test artifacts.

## Configuration
Create a `.env` file (you can copy from `.env.example`) and fill in the required variables:
```dotenv
# Telegram bot credentials
TELEGRAM_BOT_TOKEN=your_bot_token_here
TELEGRAM_CHAT_ID=your_chat_id_here

# Database (SQLite will be created automatically)
DATABASE_URL=sqlite:///cytrusbot.db

# Optional broker credentials – required only for live trading
ZERODHA_API_KEY=...
ZERODHA_API_SECRET=...
```
The `print_config_summary()` function in `config.py` will display the loaded configuration on startup.

## Running the Bot
```bash
# Activate the virtual environment if not already active
source cytrusenv/bin/activate

# Start the application (this will run all jobs once, then enter the scheduler loop)
python main.py
```
You should see log output in the console and a Telegram message confirming that **CytrusBot started**.

## Scheduler & Notifications
- Jobs are scheduled in `main.py` using the `schedule` library.
- Each job wrapper (`run_et_rss_scraper`, `run_nlp_pipeline_job`, `run_signal_generator_job`, `run_risk_manager_job`, `reset_daily_halt_job`, `send_daily_digest_job`, `run_execution_engine_job`) catches any exception, logs it, **and calls** `notify_error("<Job Name>", e)` to push a Telegram alert.
- The daily digest is sent at 15:35 IST; you can adjust the time in the scheduler block.
- To test notifications locally, you can run the helper script in `scratch/verify_jobs.py` which executes each wrapper sequentially.

## Testing
```bash
# Run the dry‑run test (covers the execution engine)
python ./scratch/verify_jobs.py

# Run the full test suite (requires network access for some integration tests)
pytest -q
```
The CI workflow executes `pytest` on every push.

## Contributing
Contributions are welcome! Please:
1. Fork the repository.
2. Create a feature branch (`git checkout -b feature/your‑feature`).
3. Ensure all tests pass (`pytest`).
4. Open a Pull Request describing the change.

Refer to the `CONTRIBUTING.md` file (to be added) for detailed guidelines.

## License
This project is licensed under the **MIT License** – see the `LICENSE` file for details.

---
*Happy trading!*
