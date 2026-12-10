#!/usr/bin/env bash
# Публикация проекта и подписанного релиза на ваш GitHub.
# Запускайте на машине, где у вас есть доступ к репозиторию (например, ваш Kali).
#
# Использование:
#   ./tools/publish.sh YOUR_GITHUB_USER/birzhevoy-robot [branch]
#
# Перед первым запуском:
#   1) в tools/build_release.py замените REPO на свой репозиторий;
#   2) пересоберите релиз:  python3 tools/build_release.py
#   (тогда package_url в manifest.json будет указывать на ваш репозиторий)
set -e
REPO="${1:-YOUR_GITHUB_USER/birzhevoy-robot}"
BRANCH="${2:-main}"
cd "$(dirname "$0")/.."

git add -A
git commit -m "release: GitHub update channel + UI redesign" || echo "(нет изменений для коммита)"
git branch -M "$BRANCH"
if git remote get-url origin >/dev/null 2>&1; then
  git remote set-url origin "https://github.com/$REPO.git"
else
  git remote add origin "https://github.com/$REPO.git"
fi
git push -u origin "$BRANCH"

echo
echo "Готово. В приложении (Настройки/Обновления) укажите репозиторий: $REPO"
echo "и нажмите «Проверить обновление»."
