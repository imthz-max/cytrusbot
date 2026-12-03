#!/bin/bash
# setup_mac.sh — CytrusBot
# Run once to set up your local Mac environment.
# Usage: chmod +x setup_mac.sh && ./setup_mac.sh

set -e   # Exit on any error

echo "🍊 CytrusBot — Mac Setup"
echo "─────────────────────────────────────"

# 1. Check the interpreter used by the signal engine.
if ! command -v python3.12 >/dev/null; then
  echo "Install Python 3.12 with brew install python@3.12"
  exit 1
fi

# 2. Create virtual environment
if [ ! -d "cytrusenv" ]; then
  echo "→ Creating virtual environment..."
  python3.12 -m venv cytrusenv
  echo "✓ venv created"
else
  echo "✓ venv already exists"
fi

# 3. Install the pipeline dependencies
source cytrusenv/bin/activate
python -c 'import sys; assert sys.version_info[:2] == (3, 12), "Use a Python 3.12 virtual environment"'
pip install --upgrade pip --quiet
pip install -r requirements.txt
echo "✓ Dependencies installed"

# 4. Copy .env template if not present
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "✓ .env created from template"
  echo ""
  echo "  ⚠️  Open .env and fill in your API keys before running!"
else
  echo "✓ .env already exists"
fi

# 5. Create db/ and logs/ directories
mkdir -p db logs
echo "✓ Directories ready"

echo ""
echo "─────────────────────────────────────"
echo "✅ Setup complete!"
echo ""
echo "Next steps:"
echo "  1. Fill in your API keys in .env"
echo "  2. source cytrusenv/bin/activate"
echo "  3. python main.py"
echo ""
echo "🍊 Let's squeeze some alpha."
