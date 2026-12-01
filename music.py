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
    """Быстрое скачивание полной музыки без рекламы, шансона и 30-секундных огрызков"""

    strings = {
        "name": "Music",
        "no_args": (
            "<b>❌ Укажи ссылку или название трека!</b>\n\n"
            "Примеры:\n"
            "• <code>.music Khalif Мальвина</code>\n"
            "• <code>.music PLUSIX Разлука</code>\n"
            "• <code>.music https://open.spotify.com/track/...</code>"
        ),
        "searching": "<b>⚡ Поиск...</b>",
        "choose": "<b>🎧 Выбери трек:</b>\n\n{}",
        "not_found": "<b>❌ Полный трек не найден.</b>",
        "error": "<b>❌ Ошибка:</b>\n<code>{}</code>",
    }

    developer = "@hardst1ly"

    JUNK_FILTER = [
        "бутырка", "михайлов", "жека", "odessa", "василевский",
        "шансон", "дискотека", "ремикс 80", "хиты 90", "готовлю трек"
    ]

    async def client_ready(self, client, db):
        self.client = client
        self.db = db
        self._cache = {}

    async def _resolve_query(self, session: aiohttp.ClientSession, raw_input: str):
        raw_input = raw_input.strip()

        if "open.spotify.com" in raw_input:
            try:
                clean_url = raw_input.split("?")[0]
                async with session.get(f"https://open.spotify.com/oembed?url={clean_url}", timeout=3.5) as r:
                    if r.status == 200:
                        d = await r.json()
                        return f"{d.get('author_name', '')} - {d.get('title', '')}".strip(" -"), True
            except Exception:
                pass

        if "music.apple.com" in raw_input:
            try:
                headers = {"User-Agent": "Mozilla/5.0"}
                async with session.get(raw_input, headers=headers, timeout=3.5) as r:
                    if r.status == 200:
                        m = re.search(r'<meta property="og:title" content="([^"]+)"', await r.text())
                        if m:
                            return m.group(1).replace(" on Apple Music", "").strip(), True
            except Exception:
                pass

        if any(x in raw_input for x in ["youtube.com", "youtu.be"]):
            try:
                async with session.get(f"https://www.youtube.com/oembed?url={raw_input}&format=json", timeout=3.5) as r:
                    if r.status == 200:
                        return re.sub(r"\(.*?\)|\[.*?\]", "", (await r.json()).get("title", "")).strip(), True
            except Exception:
                pass

        return raw_input, False

    def _clean_text(self, text: str) -> str:
        return re.sub(r"[^\w\s]", "", text).lower()

    @loader.command()
    async def musiccmd(self, message):
        """<ссылка/текст> - Скачать полную версию трека"""
        args = utils.get_args_raw(message).strip()
        reply = await message.get_reply_message()

        if not args and reply:
            args = reply.raw_text.strip()

        if not args:
            await utils.answer(message, self.strings("no_args"))
            return

        status = await utils.answer(message, self.strings("searching"))

        async with aiohttp.ClientSession() as session:
            search_query, is_direct_link = await self._resolve_query(session, args)

        reply_to = reply.id if reply else message.reply_to_msg_id
        q_clean = self._clean_text(search_query)
        tokens = [w for w in q_clean.split() if len(w) > 1]

        bots_pool = ["@vkmusic_bot", "@lybot", "@audiobooot"]
        candidates = []

        for bot_username in bots_pool:
            try:
                results = await asyncio.wait_for(
                    self.client.inline_query(bot_username, search_query),
                    timeout=4.0,
                )
                if not results:
                    continue

                for res in results:
                    doc = getattr(res.result, "document", None)
                    if not doc:
                        continue

                    # ФИЛЬТР ПО РАЗМЕРУ: отсекаем файлы меньше 1.1 МБ
                    doc_size = getattr(doc, "size", 0)
                    if doc_size and doc_size < 1_100_000:
                        continue

                    title = getattr(res, "title", "") or ""
                    desc = getattr(res, "description", "") or ""
                    duration = 0

                    attrs = [
                        a for a in getattr(doc, "attributes", [])
                        if isinstance(a, DocumentAttributeAudio)
                    ]
                    if attrs:
                        duration = getattr(attrs[0], "duration", 0) or 0
                        if attrs[0].title:
                            title = attrs[0].title
                        if attrs[0].performer:
                            desc = attrs[0].performer

                    # ФИЛЬТР ПО ДЛИТЕЛЬНОСТИ: отсекаем сниппеты и превью короче 50 секунд
                    if duration and duration < 50:
                        continue

                    full_name = f"{desc} {title}".lower()

                    if any(bad in full_name for bad in self.JUNK_FILTER if bad not in q_clean):
                        continue

                    score = sum(2 for t in tokens if t in full_name)
                    if desc and any(t in desc.lower() for t in tokens):
                        score += 3

                    candidates.append({
                        "doc": doc,
                        "title": title,
                        "performer": desc,
                        "score": score,
                    })

                if candidates:
                    break
            except Exception:
                continue

        if not candidates:
            await status.edit(self.strings("not_found"))
            return

        candidates.sort(key=lambda x: x["score"], reverse=True)
        top = candidates[0]

        # Если найдено точное совпадение — сразу отдаем трек
        if is_direct_link or (len(tokens) >= 2 and top["score"] >= 4):
            try:
                await self.client.send_file(
                    message.peer_id,
                    file=top["doc"],
                    caption="",
                    reply_to=reply_to,
                )
            except Exception as ex:
                await status.edit(self.strings("error").format(html.escape(str(ex))))
                return
            finally:
                try:
                    await self.client.delete_messages(message.peer_id, [status.id])
                except Exception:
                    pass
            return

        # Меню вариантов
        chat_id = utils.get_chat_id(message)
        selection = candidates[:5]
        self._cache[chat_id] = selection

        lines = []
        row = []
        for idx, item in enumerate(selection):
            display_name = f"{item['performer']} — {item['title']}".strip(" —")
            lines.append(f"<b>{idx + 1}.</b> <code>{html.escape(display_name)}</code>")
            row.append({
                "text": str(idx + 1),
                "callback": self._select_track,
                "args": (chat_id, idx, reply_to),
            })

        await self.inline.form(
            text=self.strings("choose").format("\n".join(lines)),
            message=status,
            reply_markup=[row],
        )

    async def _select_track(self, call, chat_id: int, idx: int, reply_to: int):
        await call.answer()
        cached = self._cache.get(chat_id)
        if not cached or idx >= len(cached):
            return

        selected = cached[idx]
        await call.delete()

        try:
            await self.client.send_file(
                chat_id,
                file=selected["doc"],
                caption="",
                reply_to=reply_to,
            )
        except Exception:
            pass