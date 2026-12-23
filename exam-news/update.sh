#!/bin/sh
# 定时更新入口：采集一次并追加日志，供定时任务调用。
DIR="/storage/Users/currentUser/Desktop/WorkBuddy/2026-12-23-15-17-41/exam-news"
cd "$DIR" || exit 1
mkdir -p data
printf '\n===== %s =====\n' "$(date '+%Y-%m-%d %H:%M:%S')" >> data/cron.log
python3 collect.py >> data/cron.log 2>&1
code=$?
echo "EXIT=$code" >> data/cron.log
# 只保留最近 400 行日志，避免无限增长
tail -n 400 data/cron.log > data/cron.log.tmp 2>/dev/null && mv data/cron.log.tmp data/cron.log
tail -n 14 data/cron.log
exit $code
# 部署环境（GitHub Actions）会直接运行 collect.py，本脚本用于本地或服务器定时调用。
