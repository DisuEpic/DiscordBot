#!/bin/bash

# Подтягиваем переменные из .env проекта
if [ -f /root/app/.env ]; then
    export $(cat /root/app/.env | grep -v '^#' | xargs)
fi

BACKUP_DIR="/root/app/backups"
mkdir -p "$BACKUP_DIR"
DATE=$(date +%F_%H-%M)
FILENAME="aigis_db_$DATE.sql.gz"
FILEPATH="$BACKUP_DIR/$FILENAME"


docker exec -t aigis_db pg_dumpall -c -U "${POSTGRES_USER:-postgres}" | gzip > "$FILEPATH"


if [ -s "$FILEPATH" ]; then

    COMMENT="📦 Автобэкап базы данных успешно создан! $DATE"
    
    curl -F chat_id="$TG_ADMIN_CHAT_ID" \
         -F document=@"$FILEPATH" \
         -F caption="$COMMENT" \
         "https://api.telegram.org/bot$TG_BACKUP_BOT_TOKEN/sendDocument" > /dev/null 2>&1

    
    find "$BACKUP_DIR" -type f -name "*.sql.gz" -mtime +7 -delete
else
    curl -s -X POST "https://api.telegram.org/bot$TG_BACKUP_BOT_TOKEN/sendMessage" \
         -d chat_id="$TG_ADMIN_CHAT_ID" \
         -d text="❌ Ошибка: бэкап базы данных не удался!" > /dev/null 2>&1
fi