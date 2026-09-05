#!/bin/bash
# setup_mac.sh — CytrusBot
# Run once to set up your local Mac environment.
# Usage: chmod +x setup_mac.sh && ./setup_mac.sh

set -e   # Exit on any error

echo "🍊 CytrusBot — Mac Setup"
echo "─────────────────────────────────────"

# 1. Check Python version (3.11+ accepted — includes 3.14)
#    NOTE: When Phase 2 starts (signal engine / pandas-ta / numpy),
#    you will need to switch to Python 3.12 specifically because
#    numba==0.61.2 (required by pandas-ta) has no wheels for 3.13+.
#    You do NOT need to switch now — Phase 1 runs fine on any 3.11+.
PYTHON=$(which python3)
PY_VERSION=$($PYTHON --version 2>&1 | awk '{print $2}')
echo "✓ Python: $PY_VERSION"

REQUIRED_MAJOR=3
REQUIRED_MINOR=11
PY_MAJOR=$(echo $PY_VERSION | cut -d. -f1)
PY_MINOR=$(echo $PY_VERSION | cut -d. -f2)

if [ "$PY_MAJOR" -lt "$REQUIRED_MAJOR" ] || ([ "$PY_MAJOR" -eq "$REQUIRED_MAJOR" ] && [ "$PY_MINOR" -lt "$REQUIRED_MINOR" ]); then
  echo "✗ Python 3.11+ required. Install via: brew install python@3.11"
  exit 1
fi

# 2. Create virtual environment
if [ ! -d "cytrusenv" ]; then
  echo "→ Creating virtual environment..."
  python3 -m venv cytrusenv
  echo "✓ venv created"
else
  echo "✓ venv already exists"
fi

# 3. Activate and install Phase 1 dependencies
#    pandas / numpy / pandas-ta are commented out in requirements.txt —
#    they require Python 3.12 and are only needed from Phase 2 onward.
#    Running without --quiet so any failures are immediately visible.
echo "→ Installing Phase 1 dependencies..."
source cytrusenv/bin/activate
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
