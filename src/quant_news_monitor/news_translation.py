from __future__ import annotations

import copy
import hashlib
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import urllib.request
from collections import Counter
from decimal import Decimal
from pathlib import Path


MODEL_VERSION = "opus-mt-en-zh-q8-sentencepiece-checked-v4-protected-names"

# Translation backlog caps. Every render enqueues titles + summaries and one
# worker translates them one by one; without a cap the queue grows without
# bound (637 pending observed) and fresh headlines wait behind stale ones.
MAX_PENDING_TRANSLATIONS = 400
MAX_PENDING_BEFORE_SUMMARY_SKIP = 200

# Proper names the local model mangles (Micron -> "微微", Dow Jones Futures
# -> "道琼斯·琼斯·未来"). They are swapped for rare letter-only placeholders
# before translation and restored as the standard Chinese name afterwards.
# Letter-only (no digits) so numeric_facts() validation is unaffected.
# Longest phrases first so "Dow Jones Futures" wins over "Dow Jones";
# bare "Futures" is deliberately not protected (only the index phrase).
# Entries flagged case-sensitive avoid matching ordinary words (meta, amd).
_PROTECTED_NAMES = (
    ("Dow Jones Futures", "道琼斯期货", False),
    ("SK hynix", "SK海力士", False),
    ("Dow Jones", "道琼斯", False),
    ("Micron", "美光", False),
    ("Nvidia", "英伟达", False),
    ("Broadcom", "博通", False),
    ("Oracle", "甲骨文", False),
    ("Apple", "苹果", False),
    ("Tesla", "特斯拉", False),
    ("Microsoft", "微软", False),
    ("Amazon", "亚马逊", False),
    ("Alphabet", "谷歌", False),
    ("Google", "谷歌", False),
    ("Meta", "Meta", True),
    ("AMD", "AMD", True),
    ("Intel", "英特尔", False),
    ("TSMC", "台积电", True),
    ("Samsung", "三星", False),
)
_PROTECTED_PATTERNS = tuple(
    (re.compile(r"\b" + re.escape(name) + r"\b",
                0 if case_sensitive else re.IGNORECASE), chinese)
    for name, chinese, case_sensitive in _PROTECTED_NAMES
)


def protect_names(text: str) -> tuple[str, dict[str, tuple[str, int]]]:
    # Returns (protected text, {placeholder: (chinese name, occurrences)}).
    # One placeholder per distinct Chinese name; placeholders already present
    # in the source are skipped so restoration stays unambiguous.
    mapping: dict[str, tuple[str, int]] = {}
    by_chinese: dict[str, str] = {}
    for pattern, chinese in _PROTECTED_PATTERNS:
        if not pattern.search(text):
            continue
        placeholder = by_chinese.get(chinese)
        if placeholder is None:
            index = len(by_chinese)
            while True:
                placeholder = "ZQXJ" + chr(ord("A") + index) + "VKZ"
                if placeholder not in text and placeholder not in mapping:
                    break
                index += 1
            by_chinese[chinese] = placeholder
            mapping[placeholder] = (chinese, 0)
        text, count = pattern.subn(placeholder, text)
        name, seen = mapping[placeholder]
        mapping[placeholder] = (name, seen + count)
    return text, mapping


def restore_names(translated: str, mapping: dict[str, tuple[str, int]]) -> str | None:
    # SentencePiece decoding may insert spaces inside a placeholder or change
    # its case, so match tolerantly; any placeholder that is missing,
    # duplicated or mangled beyond that returns None and the caller falls
    # back to translating the unprotected original.
    for placeholder, (chinese, expected) in mapping.items():
        pattern = re.compile(r"\s*".join(map(re.escape, placeholder)), re.IGNORECASE)
        translated, count = pattern.subn(chinese, translated)
        if count != expected:
            return None
    return translated


def numeric_facts(text: str) -> Counter:
    scales = {"trillion": "1e12", "billion": "1e9", "million": "1e6", "thousand": "1e3",
              "万亿": "1e12", "亿": "1e8", "億": "1e8", "万": "1e4", "萬": "1e4", "千": "1e3"}
    facts = Counter()
    for match in re.finditer(r"(\d+(?:[, ]\d{3})*(?:\.\d+)?)\s*(trillion|billion|million|thousand|万亿|亿|億|万|萬|千|percent|per cent|%)?", text, re.I):
        value = Decimal(match[1].replace(",", "").replace(" ", "")) * Decimal(scales.get((match[2] or "").lower(), "1"))
        unit = "%" if (match[2] or "").lower() in {"%", "percent", "per cent"} else "number"
        before, after = text[max(0, match.start()-1):match.start()], text[match.end():match.end()+3]
        if before == "$" or after.startswith("美元"):
            unit = "USD"
        facts[(value, unit)] += 1
    return facts


def translation_is_safe(original: str, translated: str) -> bool:
    if not re.search(r"[\u3400-\u9fff]", translated):
        return False
    if numeric_facts(original) != numeric_facts(translated):
        return False
    if re.search(r"(.{3,16})\1{2,}", translated):
        return False
    # Degenerate model output: one character (or a two-character unit) stamped
    # over and over, e.g. "黄黄黄". The old check only caught repeats of
    # 3-16 character blocks, so single-character stutter passed as safe.
    if re.search(r"([\u3400-\u9fff])\1{2,}", translated):
        return False
    if re.search(r"([\u3400-\u9fff]{2})\1{2,}", translated):
        return False
    # Length collapse: a long English headline rendered as a couple of
    # characters means the model dropped most of the content.
    latin_words = len(re.findall(r"[A-Za-z]+", original))
    if latin_words >= 8 and len(translated) < max(4, latin_words * 2 // 3):
        return False
    return True


_USD_AMOUNT = r"\$(?:\d{1,3}(?:,\d{3})+|\d{1,10})(?:\.\d{1,8})? (?:million|billion|trillion|thousand)"
_PROJECT_QUESTION = re.compile(
    r"(?P<question>Why|How) is (?P<issuer>[A-Z][A-Z .&'-]{0,60}?) "
    r"\((?P<ticker>[A-Z][A-Z.\-]{0,9})\) (?:tied|linked|connected) to an? "
    r"(?:US(?:D )?)?" + _USD_AMOUNT + r" (?P<project>[A-Z]+(?:[ -][A-Z]+){0,3}) (?:build|construction project)\?"
    r"(?P<publisher> - [A-Z][A-Z .&'-]{0,60})?", re.I | re.ASCII,
)


def _source_dollar_amount(text: str, market: str) -> str | None:
    """Extract a single, positive USD amount; never infer a missing unit or exchange rate."""
    match = re.search(r"(?<![\w$€£¥+\-])(?P<us>US(?:D )?)?" + _USD_AMOUNT + r"\b", text, re.I)
    if not match or (not match["us"] and market != "US"):
        return None
    if re.search(r"[%€£¥~≈–—]|\b(?:HKD|CAD|AUD|NZD|SGD|CNY|RMB|EUR|GBP|JPY|yen|euros?|pesos?|"
                 r"Canadian|Australian|Singapore|Hong Kong|New Zealand|per share|price target|trades at|"
                 r"up to|at least|about|around|could|would|forecasts?|estimated|if)\b", text, re.I):
        return None
    facts = numeric_facts(text)
    if sum(facts.values()) != 1:
        return None
    amount, currency = next(iter(facts))
    if currency != "USD" or amount <= 0:
        return None
    for factor, unit in ((10**12, "万亿"), (10**8, "亿"), (10**4, "万"), (1, "")):
        if amount >= factor or factor == 1:
            return format((amount / factor).normalize(), "f") + unit + "美元"


def _source_project_question(text: str, market: str) -> str | None:
    """Fully render the source relationship only when the entire question is accounted for."""
    match = _PROJECT_QUESTION.fullmatch(text)
    figure = _source_dollar_amount(text, market) if match else None
    if not figure:
        return None
    project = f"一项规模为{figure}的「{match['project']}」建设项目"
    question = f"为何与{project}有关" if match["question"].lower() == "why" else f"与{project}有何关联"
    rendered = f"{match['issuer']}（{match['ticker']}）{question}？{match['publisher'] or ''}"
    return rendered if translation_is_safe(text, rendered) else None


def needs_translation(text: str) -> bool:
    chinese = len(re.findall(r"[\u3400-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return bool(re.search(r"[A-Za-z]{3,}", text) and (not chinese or latin > chinese * 3))


def is_chinese_headline(title: str, source: str = "") -> bool:
    suffix = " - " + source
    if source and title.endswith(suffix):
        title = title[:-len(suffix)]
    chinese = len(re.findall(r"[\u3400-\u9fff]", title))
    return chinese >= 3 and chinese * 3 >= len(re.findall(r"[A-Za-z]", title))


class NewsTranslator:
    """Display-only translation; raw evidence and financial analysis stay unchanged."""

    def __init__(self, root: Path, *, translate=None, enabled=True):
        self.root = root
        self.path = root / "data" / "news_translations.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path)
        try:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS translations (key TEXT PRIMARY KEY, text TEXT NOT NULL)")
            self._cache = dict(db.execute("SELECT key, text FROM translations"))
        finally:
            db.close()
        self._jobs = queue.PriorityQueue(maxsize=2000)
        self._pending = set()
        self._failed_until = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._process = None
        self._responses = queue.Queue()
        self._translate = translate
        self._state = "waiting"
        self._error = None
        self.enabled = enabled
        self._consumers: set[str] = set()
        if not enabled:
            self._state = "disabled"
        self._sequence = 0

    def start(self):
        if (self.enabled or self._consumers) and (self._thread is None or not self._thread.is_alive()):
            self._thread = threading.Thread(target=self._run, name="news-chinese", daemon=True)
            self._thread.start()

    def set_consumer_enabled(self, consumer_key: str, enabled: bool) -> None:
        with self._lock:
            if enabled:
                self._consumers.add(consumer_key)
                if self._state == "disabled":
                    self._state = "waiting"
            else:
                self._consumers.discard(consumer_key)
                if not self.enabled and not self._consumers:
                    self._state = "disabled"
        self.start()

    def set_enabled(self, enabled):
        with self._lock:
            if self.enabled == enabled:
                return
            self.enabled = enabled
            self._state = "waiting" if (enabled or self._consumers) else "disabled"
        self.start()

    def shutdown(self):
        self._stop.set()
        self._close_worker()
        if self._thread:
            self._thread.join(timeout=3)

    def status(self):
        with self._lock:
            return {"state": self._state, "enabled": self.enabled, "error": self._error,
                    "pending": len(self._pending), "cached": len(self._cache),
                    "engine": "本机英译中 · 机器翻译", "original_preserved": True}

    def lookup(self, text: str, *, priority=0, market="", force: bool = False):
        if not needs_translation(text):
            return text, "original"
        if not self.enabled and not force:
            return None, "disabled"
        if len(text) > 1600:
            return None, "too_long"
        key = hashlib.sha256((MODEL_VERSION + text).encode()).hexdigest()
        with self._lock:
            if key in self._cache:
                return self._cache[key], "translated"
            # A rejected model output may have lost a factor of ten or its currency.
            # Only this fully recognized source construction can bypass the worker.
            verified = _source_project_question(text, market)
            if verified is not None:
                return verified, "translated"
            if self._failed_until.get(key, 0) > time.monotonic():
                return None, "unavailable"
            if key not in self._pending:
                # Bound the backlog: past the cap, summaries (priority > 0)
                # are skipped and titles wait instead of growing the queue
                # without bound. lookup() returns "waiting" either way, so
                # the UI keeps showing the English original.
                if len(self._pending) >= MAX_PENDING_TRANSLATIONS:
                    return None, "waiting"
                if priority > 0 and len(self._pending) >= MAX_PENDING_BEFORE_SUMMARY_SKIP:
                    return None, "waiting"
                try:
                    self._sequence += 1
                    self._jobs.put_nowait((priority, self._sequence, key, text))
                    self._pending.add(key)
                except queue.Full:
                    return None, "waiting"
        return None, "pending"

    def decorate(self, value, *, force: bool = False):
        result = copy.deepcopy(value)

        def visit(item):
            if isinstance(item, list):
                for child in item:
                    visit(child)
            elif isinstance(item, dict):
                for child in list(item.values()):
                    if isinstance(child, (list, dict)):
                        visit(child)
                for field in ("title", "summary", "news_summary", "evidence_title", "text"):
                    text = item.get(field)
                    if isinstance(text, str) and text:
                        translated, status = self.lookup(text, priority=0 if field == "title" else 10, market=item.get("market", ""), force=force)
                        item[field + "_zh"] = translated
                        item[field + "_translation_status"] = status
                        if field == "title":
                            item.pop("title_source_amount_zh", None)
                            if status in {"pending", "waiting", "unavailable"}:
                                amount = _source_dollar_amount(text, item.get("market", ""))
                                if amount:
                                    item["title_source_amount_zh"] = amount

        visit(result)
        return result

    def _close_worker(self):
        process, self._process = self._process, None
        if process:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            for stream in (process.stdin, process.stdout):
                if stream:
                    stream.close()

    def _read_response(self, timeout):
        deadline = time.monotonic() + timeout
        while not self._stop.is_set() and time.monotonic() < deadline:
            try:
                response = self._responses.get(timeout=0.5)
            except queue.Empty:
                continue
            if response is None:
                raise RuntimeError("Translation worker exited")
            return response
        raise RuntimeError("Translation worker timed out or stopped")

    def _start_worker(self):
        import sentencepiece
        resources = Path(os.environ.get("STOCK_RESOURCE_ROOT", self.root))
        tokenizer = resources / "data" / "translation-models" / "marian-tokenizer"
        # Windows native tokenizer file APIs cannot reliably open Unicode paths.
        self._source_sp = sentencepiece.SentencePieceProcessor(model_proto=(tokenizer / "source.spm").read_bytes())
        self._target_sp = sentencepiece.SentencePieceProcessor(model_proto=(tokenizer / "target.spm").read_bytes())
        self._vocab = json.loads((tokenizer / "vocab.json").read_text(encoding="utf-8"))
        self._reverse_vocab = {value: key for key, value in self._vocab.items()}
        node = os.environ.get("STOCK_NODE_EXECUTABLE") or shutil.which("node")
        script = resources / "translation_runtime" / "worker.mjs"
        if not node or not script.exists():
            raise RuntimeError("Local translation runtime is unavailable")
        env = os.environ.copy()
        # Node does not otherwise inherit Windows system proxy settings.
        for protocol, proxy in urllib.request.getproxies().items():
            if protocol in {"http", "https"}:
                env.setdefault(protocol.upper() + "_PROXY", proxy)
        env["NODE_USE_ENV_PROXY"] = "1"
        self._responses = queue.Queue()
        with (self.root / "data" / "translation-worker.log").open("a", encoding="utf-8") as log:
            process = subprocess.Popen([node, str(script)], cwd=self.root, env=env,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                       encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._process = process
        responses = self._responses

        def read_lines():
            try:
                for line in process.stdout:
                    try:
                        responses.put(json.loads(line))
                    except ValueError:
                        continue
            except (OSError, ValueError):
                pass
            finally:
                responses.put(None)

        threading.Thread(target=read_lines, name="translation-output", daemon=True).start()
        if not self._read_response(120).get("ready"):
            raise RuntimeError("Translation worker is not ready")

    def _translate_once(self, text, key):
        if self._translate:
            return self._translate(text)
        if not self._process:
            self._state = "loading"
            self._start_worker()
        pieces = self._source_sp.encode(text, out_type=str)
        input_ids = [self._vocab.get(piece, self._vocab["<unk>"]) for piece in pieces] + [self._vocab["</s>"]]
        self._process.stdin.write(json.dumps({"id": key, "input_ids": input_ids}) + "\n")
        self._process.stdin.flush()
        response = self._read_response(120)
        if response.get("id") != key:
            raise RuntimeError("Translation response mismatch")
        tokens = [self._reverse_vocab[token] for token in response.get("output_ids", [])
                  if token in self._reverse_vocab and self._reverse_vocab[token] not in {"</s>", "<pad>"}]
        return self._target_sp.decode_pieces(tokens)

    def _run(self):
        retry_at = 0
        while not self._stop.is_set():
            if not self.enabled and not self._consumers:
                self._state = "disabled"
                self._close_worker()
                self._stop.wait(0.5)
                continue
            if self._stop.wait(max(0, retry_at - time.monotonic())):
                break
            try:
                _, _, key, original = self._jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self._state = "translating"
                protected, name_mapping = protect_names(original)
                translated = self._translate_once(protected, key)
                if name_mapping and isinstance(translated, str):
                    restored = restore_names(translated, name_mapping)
                    if restored is None:
                        # Placeholder damaged by the model: fall back to the
                        # previous unprotected behaviour for this headline.
                        translated = self._translate_once(original, key)
                    else:
                        translated = restored
                if not isinstance(translated, str) or not translation_is_safe(original, translated):
                    self._failed_until[key] = time.monotonic() + 300
                    self._state = "ready"
                    self._error = "部分译文未通过数字或文本校验，保留原文；其他新闻继续翻译"
                    continue
                db = sqlite3.connect(self.path, timeout=10)
                try:
                    with db:
                        db.execute("INSERT OR REPLACE INTO translations VALUES (?,?)", (key, translated))
                finally:
                    db.close()
                with self._lock:
                    self._cache[key] = translated
                self._state = "ready"
                self._error = None
            except Exception as exc:
                self._state = "unavailable"
                self._error = f"{type(exc).__name__}: {exc}"
                self._failed_until[key] = time.monotonic() + 300
                self._close_worker()
                retry_at = time.monotonic() + 30
            finally:
                with self._lock:
                    self._pending.discard(key)
                self._jobs.task_done()
