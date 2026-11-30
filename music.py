# meta developer: @hardst1ly
# scope: hikka_only
# requires: aiohttp

import re
import html
import asyncio
import aiohttp
from telethon.tl.types import DocumentAttributeAudio

from .. import loader, utils


@loader.tds
class MusicMod(loader.Module):
    """Скачивание треков чистым файлом без зависаний и рекламы"""

    strings = {
        "name": "Music",
        "no_args": (
            "<b>❌ Укажи ссылку или название трека!</b>\n\n"
            "Примеры:\n"
            "• <code>.music PLUSIX Разлука</code>\n"
            "• <code>.music https://open.spotify.com/track/...</code>\n"
            "• <code>.music Экзотик ватсап</code>"
        ),
        "searching": "<b>🔍 Поиск трека...</b>",
        "sending": "<b>⏳ Отправка чистого MP3...</b>",
        "not_found": "<b>❌ Трек не найден.</b>",
        "error": "<b>❌ Ошибка:</b>\n<code>{}</code>",
    }

    developer = "@hardst1ly"

    async def client_ready(self, client, db):
        self.client = client
        self.db = db

    async def _resolve_query(self, session: aiohttp.ClientSession, raw_input: str) -> str:
        raw_input = raw_input.strip()

        # 1. Spotify
        if "open.spotify.com" in raw_input:
            try:
                clean_url = raw_input.split("?")[0]
                async with session.get(f"https://open.spotify.com/oembed?url={clean_url}", timeout=5) as r:
                    if r.status == 200:
                        data = await r.json()
                        title = data.get("title", "")
                        artist = data.get("author_name", "")
                        return f"{artist} - {title}" if artist else title
            except Exception:
                pass

        # 2. Apple Music
        if "music.apple.com" in raw_input:
            try:
                headers = {"User-Agent": "Mozilla/5.0"}
                async with session.get(raw_input, headers=headers, timeout=5) as r:
                    if r.status == 200:
                        text = await r.text()
                        m_title = re.search(r'<meta property="og:title" content="([^"]+)"', text)
                        if m_title:
                            return m_title.group(1).replace(" on Apple Music", "")
            except Exception:
                pass

        # 3. YouTube
        if any(x in raw_input for x in ["youtube.com", "youtu.be"]):
            try:
                async with session.get(f"https://www.youtube.com/oembed?url={raw_input}&format=json", timeout=5) as r:
                    if r.status == 200:
                        y_data = await r.json()
                        return re.sub(r"\(.*?\)|\[.*?\]", "", y_data.get("title", "")).strip()
            except Exception:
                pass

        return raw_input

    def _score_match(self, query: str, title: str, performer: str) -> int:
        tokens = [t.lower() for t in re.findall(r"\w+", query) if len(t) > 1]
        if not tokens:
            return 0
        target = f"{performer} {title}".lower()
        return sum(1 for token in tokens if token in target)

    @loader.command()
    async def musiccmd(self, message):
        """<ссылка/текст> - Скачать трек чистым файлом"""
        args = utils.get_args_raw(message).strip()
        reply = await message.get_reply_message()

        if not args and reply:
            args = reply.raw_text.strip()

        if not args:
            await utils.answer(message, self.strings("no_args"))
            return

        status = await utils.answer(message, self.strings("searching"))

        async with aiohttp.ClientSession() as session:
            search_query = await self._resolve_query(session, args)

        reply_to = reply.id if reply else message.reply_to_msg_id
        bots_pool = ["@vkmusic_bot", "@lybot", "@audiobooot"]

        best_result = None
        highest_score = -1

        for bot_username in bots_pool:
            try:
                results = await asyncio.wait_for(
                    self.client.inline_query(bot_username, search_query),