#!/bin/sh
# Пересчитать монитор, сохранить данные в main и опубликовать страницу в ветку gh-pages (GitHub Pages).
# Работает и в GitHub Actions, и на Mac (например, из launchd раз в сутки).
set -e
REPO=$(cd "$(dirname "$0")" && pwd)
cd "$REPO"
export PATH="$HOME/.local/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:$PATH"

git pull -q --rebase origin main || true
python3 -I update.py

# данные — в main (ежедневный коммит заодно держит расписание Actions активным)
git add data/monitor.json
if ! git diff --cached --quiet; then
  git commit -q -m "Данные монитора на $(date -u +%Y-%m-%d)"
  git push -q origin HEAD:main
fi

# страница — в gh-pages, одним коммитом без истории
W=$(mktemp -d)
git worktree add -q --detach "$W"
(
  cd "$W"
  git checkout -q --orphan pages-tmp
  git rm -rq --cached . >/dev/null
  find . -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
  cp "$REPO/site/index.html" .
  touch .nojekyll
  git add index.html .nojekyll
  git commit -q -m "Монитор на $(date -u +%Y-%m-%d\ %H:%M) UTC"
  git push -q -f origin HEAD:gh-pages
)
git worktree remove --force "$W"
git branch -D pages-tmp >/dev/null 2>&1 || true
echo "Опубликовано: $(date)"
