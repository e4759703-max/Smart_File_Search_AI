#!/usr/bin/env bash
# Usage (Termux or any shell):  GH_TOKEN=<new token> GH_USER=<your github username> ./push.sh [repo-name]
# Creates the repo if needed, pushes the code, and GitHub Actions builds the APK automatically.
set -e
REPO="${1:-Smart_File_Search_AI}"
: "${GH_TOKEN:?set GH_TOKEN}"; : "${GH_USER:?set GH_USER}"
curl -s -o /dev/null -X POST -H "Authorization: token $GH_TOKEN" https://api.github.com/user/repos \
  -d "{\"name\":\"$REPO\",\"private\":false}" || true
[ -d .git ] || git init -b main
git add -A
git -c user.name="$GH_USER" -c user.email="$GH_USER@users.noreply.github.com" commit -m "Smart File Search AI 2.0" || true
git remote remove origin 2>/dev/null || true
git remote add origin "https://$GH_USER:$GH_TOKEN@github.com/$GH_USER/$REPO.git"
git push -u origin main --force
git remote set-url origin "https://github.com/$GH_USER/$REPO.git"   # remove the token from .git/config
echo "Done. Open: https://github.com/$GH_USER/$REPO/actions  (APK appears in Releases -> latest)"
