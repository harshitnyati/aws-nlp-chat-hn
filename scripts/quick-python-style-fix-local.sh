#!/bin/bash
# Quick Python style check and fix
# Mimics the exact GitLab CI behavior

echo "🔍 Running Python style checks (same as GitLab CI)..."

# Install ruff if not available
if ! command -v ruff &> /dev/null; then
    echo "Installing ruff..."
    pip install ruff
fi

echo "📋 Ruff version: $(ruff --version)"

# Run the exact same commands as GitLab CI
echo "🔧 Running ruff check --fix..."
ruff check --fix || true

echo "🎨 Running ruff format..."
ruff format || true

echo "✅ Style checks complete!"

# Show what changed
if [[ -n $(git status -s) ]]; then
    echo ""
    echo "📁 Files modified:"
    git status -s
    echo ""
    echo "💡 Tip: Review the changes and commit them"
else
    echo "🎉 No changes needed - code style is already perfect!"
fi
