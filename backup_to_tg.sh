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

# 1. Делаем дамп из контейнера PostgreSQL
docker exec -t aigis_db pg_dumpall -c -U "${POSTGRES_USER:-postgres}" | gzip > "$FILEPATH"

# Проверяем, что файл создался и он не пустой
if [ -s "$FILEPATH" ]; then
    # 2. Отправляем файл в Telegram через curl
    COMMENT="📦 Автобэкап базы данных успешно создан!\nСервер: Localhost\nДата: $DATE"
    
    curl -F chat_id="$TG_ADMIN_CHAT_ID" \
         -F document=@"$FILEPATH" \
         -F caption="$COMMENT" \
         "https://api.telegram.org/bot$TG_BACKUP_BOT_TOKEN/sendDocument" > /dev/null 2>&1

    # 3. Удаляем локальные бэкенды старше 7 дней, чтобы не забивать диск
    find "$BACKUP_DIR" -type f -name "*.sql.gz" -mtime +7 -delete
else
    # Если ошибка бэкапа — шлём текстовое уведомление
    curl -s -X POST "https://api.telegram.org/bot$TG_BACKUP_BOT_TOKEN/sendMessage" \
         -d chat_id="$TG_ADMIN_CHAT_ID" \
         -d text="❌ Ошибка: бэкап базы данных не удался!" > /dev/null 2>&1
fi