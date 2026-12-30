"""Identity and portfolio grants for the hosted workspace."""
from contextlib import closing
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time


SHARED_WORKSPACE = "MH"


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64*1024**2)


def login_name(value):
    value = str(value).strip().casefold()
    if not re.fullmatch(r"[\w.@+-]{2,80}", value):
        raise ValueError("账号须为 2 至 80 个字母、数字、汉字或邮箱字符")
    return value


def login_rate_key(account, source):
    """Bucket for one account from one source.

    ``source`` must be the socket peer address, never a forwarded header:
    behind the reverse proxy every request shares the proxy's address, so
    the account half of the key is what separates users there, and a forged
    X-Forwarded-For cannot reset or move a bucket. The account is hashed so
    submitted names (or a legacy invitation code) are not kept in memory.
    Unknown and known accounts are keyed identically, so hitting the limit
    reveals nothing about whether an account exists.
    """
    normalized = str(account).strip().casefold()[:80]
    return hashlib.sha256(normalized.encode()).hexdigest(), str(source)[:64]


class LoginRateLimiter:
    """Sliding-window cap on failed credential checks, per login_rate_key.

    After ``limit`` failures inside ``window`` seconds further attempts are
    refused before any password hashing runs, until the oldest failure
    ages out; refused attempts are not recorded, so spamming cannot extend
    the lockout. A success clears the bucket. State is in-memory only (a
    restart resets it) and bounded to ``max_keys`` buckets.
    """

    def __init__(self, *, limit=8, window=300.0, max_keys=4096, clock=time.monotonic):
        self.limit = limit
        self.window = window
        self.max_keys = max_keys
        self._clock = clock
        self._failures = {}
        self._lock = threading.Lock()

    def _recent(self, key, now):
        # Caller holds the lock. Drop this bucket's expired failures.
        stamps = [at for at in self._failures.get(key, ()) if now - at < self.window]
        if stamps:
            self._failures[key] = stamps
        else:
            self._failures.pop(key, None)
        return stamps

    def retry_after(self, key):
        """Seconds until another attempt is allowed, or 0 if allowed now."""
        now = self._clock()
        with self._lock:
            stamps = self._recent(key, now)
            if len(stamps) < self.limit:
                return 0.0
            return max(0.0, stamps[0] + self.window - now)

    def record_failure(self, key):
        now = self._clock()
        with self._lock:
            stamps = self._recent(key, now)
            if len(stamps) >= self.limit:
                return
            if not stamps and len(self._failures) >= self.max_keys:
                for other in list(self._failures):
                    self._recent(other, now)
                while len(self._failures) >= self.max_keys:
                    oldest = min(self._failures, key=lambda other: self._failures[other][-1])
                    del self._failures[oldest]
            self._failures[key] = [*stamps, now]

    def record_success(self, key):
        with self._lock:
            self._failures.pop(key, None)


class HostedAccounts:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS members (
                    id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt BLOB NOT NULL,
                    verifier BLOB NOT NULL, enabled INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE IF NOT EXISTS invitations (
                    token TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY, member TEXT NOT NULL, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS book_grants (
                    member TEXT NOT NULL REFERENCES members(id), book TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('view','edit')), PRIMARY KEY(member,book));
                CREATE TABLE IF NOT EXISTS account_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
                CREATE TABLE IF NOT EXISTS group_books (
                    group_id INTEGER NOT NULL REFERENCES account_groups(id) ON DELETE CASCADE,
                    book TEXT NOT NULL, PRIMARY KEY(group_id,book));
                CREATE TABLE IF NOT EXISTS enrollments (
                    name TEXT PRIMARY KEY, display_name TEXT NOT NULL,
                    group_id INTEGER REFERENCES account_groups(id) ON DELETE SET NULL,
                    login_alias TEXT UNIQUE);
                CREATE TABLE IF NOT EXISTS release_reads (
                    member TEXT NOT NULL, release TEXT NOT NULL, read_at INTEGER NOT NULL,
                    PRIMARY KEY(member,release));
            """)
            with db:
                db.execute("BEGIN IMMEDIATE")
                if "role" not in {row["name"] for row in db.execute("PRAGMA table_info(group_books)")}:
                    db.execute("ALTER TABLE group_books ADD COLUMN role TEXT NOT NULL DEFAULT 'view' CHECK(role IN ('view','edit'))")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def invite(self, name, group=None):
        display = str(name).strip()
        name = login_name(name)
        token = secrets.token_urlsafe(15)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if name in {"stock", "admin"} or db.execute("SELECT 1 FROM members WHERE name=?", (name,)).fetchone():
                raise ValueError("账号已存在")
            if group and not db.execute("SELECT 1 FROM account_groups WHERE id=?", (group,)).fetchone():
                raise ValueError("群组不存在")
            db.execute("INSERT OR REPLACE INTO invitations VALUES(?,?,?)",
                       (digest(token), name, int(time.time()) + 72*3600))
            db.execute("""INSERT INTO enrollments(name,display_name,group_id) VALUES(?,?,?)
                ON CONFLICT(name) DO UPDATE SET display_name=excluded.display_name,group_id=excluded.group_id""",
                (name, display, group or None))
        return token

    def release_read(self, member, release):
        with closing(self.connect()) as db:
            return db.execute("SELECT 1 FROM release_reads WHERE member=? AND release=?",
                              (member, release)).fetchone() is not None

    def mark_release_read(self, member, release):
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO release_reads VALUES(?,?,?)",
                       (member, release, int(time.time())))

    def activate(self, code, password, *, ticket=""):
        if not isinstance(password, str) or not 12 <= len(password) <= 256:
            raise ValueError("请设置 12 至 256 个字符的密码")
        legacy_token = re.fullmatch(r"[A-Za-z0-9_-]{43}", ticket or code)
        if ticket:
            name = login_name(code)
        elif legacy_token:
            # Old invitations were redeemed by entering the random token directly.
            name = None
        else:
            raise ValueError("请用账号 ID 和登录密码登录")
        hashed = digest(ticket or code)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            invite = db.execute("SELECT name FROM invitations WHERE token=? AND expires>?",
                                (hashed, time.time())).fetchone()
            if invite is None or (name is not None and name != invite["name"]):
                raise ValueError("邀请码与链接不匹配或邀请已失效，请核对个人激活链接")
            member, salt = secrets.token_hex(16), secrets.token_bytes(16)
            db.execute("INSERT INTO members(id,name,salt,verifier) VALUES(?,?,?,?)",
                       (member, invite["name"], salt, password_hash(password, salt)))
            db.execute("""INSERT INTO enrollments(name,display_name,login_alias) VALUES(?,?,?)
                ON CONFLICT(name) DO UPDATE SET login_alias=excluded.login_alias""",
                (invite["name"], invite["name"], hashed if legacy_token else None))
            db.execute("DELETE FROM invitations WHERE token=?", (hashed,))
        return member

    def authenticate(self, name, password):
        normalized = login_name(name)
        with closing(self.connect()) as db:
            row = db.execute("""SELECT m.* FROM members m LEFT JOIN enrollments e ON e.name=m.name
                WHERE m.enabled=1 AND (m.name=? OR e.login_alias=?) ORDER BY (m.name=?) DESC LIMIT 1""",
                (normalized, digest(name.strip()), normalized)).fetchone()
        if row:
            return row["id"] if hmac.compare_digest(password_hash(password, row["salt"]), row["verifier"]) else None
        # A pending member's issued password can be used on the ordinary login form.
        try:
            return self.activate(normalized, password, ticket=password)
        except ValueError:
            return None

    def change_password(self, member, current, new):
        if not 12 <= len(new) <= 256 or len(current) > 256:
            raise ValueError("新密码须为 12 至 256 个字符")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT salt,verifier FROM members WHERE id=? AND enabled=1", (member,)).fetchone()
            if not row or not hmac.compare_digest(password_hash(current, row["salt"]), row["verifier"]):
                raise ValueError("当前密码错误")
            salt = secrets.token_bytes(16)
            db.execute("UPDATE members SET salt=?,verifier=? WHERE id=?", (salt,password_hash(new,salt),member))
            db.execute("DELETE FROM sessions WHERE member=?", (member,))

    def session(self, member, *, client="web"):
        if client not in {"web", "mini"}:
            raise ValueError("Unknown session client")
        token = ("mini_" if client == "mini" else "") + secrets.token_urlsafe(32)
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(token), member, int(time.time())+7*86400))
        return token

    def identify(self, token):
        if not token:
            return None
        with closing(self.connect()) as db:
            row = db.execute("""SELECT s.member FROM sessions s LEFT JOIN members m ON s.member=m.id
                WHERE s.token=? AND s.expires>? AND (s.member='stock' OR m.enabled=1)""",
                (digest(token), time.time())).fetchone()
            return row["member"] if row else None

    def logout(self, token):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM sessions WHERE token=?", (digest(token),))

    def members(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute("""SELECT m.id,m.name,m.enabled,
                coalesce(e.display_name,m.name) AS display_name,e.group_id FROM members m
                LEFT JOIN enrollments e ON e.name=m.name ORDER BY m.name""")]

    def invites(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute("""SELECT i.name,coalesce(e.display_name,i.name) AS display_name,
                e.group_id FROM invitations i LEFT JOIN enrollments e ON e.name=i.name
                WHERE i.expires>? ORDER BY i.name""", (time.time(),))]

    def revoke_invite(self, name):
        with closing(self.connect()) as db, db:
            name = login_name(name)
            if db.execute("DELETE FROM invitations WHERE name=?", (name,)).rowcount:
                db.execute("DELETE FROM enrollments WHERE name=?", (name,))

    def groups(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute("SELECT id,name FROM account_groups ORDER BY name")]

    def create_group(self, name):
        name = name.strip()
        if not 1 <= len(name) <= 60 or not name.isprintable():
            raise ValueError("群组名称须为 1 至 60 个可见字符")
        with closing(self.connect()) as db, db:
            try:
                return db.execute("INSERT INTO account_groups(name) VALUES(?)", (name,)).lastrowid
            except sqlite3.IntegrityError as exc:
                raise ValueError("群组名称已存在") from exc

    def remove_group(self, group):
        with closing(self.connect()) as db, db:
            if not db.execute("DELETE FROM account_groups WHERE id=?", (group,)).rowcount:
                raise ValueError("群组不存在")

    def set_group(self, name, group):
        name = login_name(name)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT name FROM members WHERE name=? UNION SELECT name FROM invitations WHERE name=?",
                              (name, name)).fetchone():
                raise ValueError("成员或邀请不存在")
            if group and not db.execute("SELECT id FROM account_groups WHERE id=?", (group,)).fetchone():
                raise ValueError("群组不存在")
            db.execute("""INSERT INTO enrollments(name,display_name,group_id) VALUES(?,?,?)
                ON CONFLICT(name) DO UPDATE SET group_id=excluded.group_id""", (name,name,group or None))

    def group_books(self, group):
        with closing(self.connect()) as db:
            return dict(db.execute("SELECT book,role FROM group_books WHERE group_id=? ORDER BY book", (group,)))

    def shared_group(self):
        """Resolve the shared workspace using the same NOCASE key as membership."""
        with closing(self.connect()) as db:
            return db.execute("SELECT id,name FROM account_groups WHERE name=?", (SHARED_WORKSPACE,)).fetchone()

    def workspace_membership(self, member):
        """Read activation and workspace identity in the same database snapshot."""
        with closing(self.connect()) as db:
            return db.execute("""SELECT m.enabled,g.id AS shared_group FROM members m
                LEFT JOIN enrollments e ON m.name=e.name
                LEFT JOIN account_groups g ON g.id=e.group_id AND g.name=?
                WHERE m.id=?""", (SHARED_WORKSPACE, member)).fetchone()

    def shared_workspace_group(self, member):
        row = self.workspace_membership(member)
        return row["shared_group"] if row and row["enabled"] else None

    def share_book(self, group, book, grant, role="view"):
        if role not in {"view", "edit"}:
            raise ValueError("请选择查看或编辑权限")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM account_groups WHERE id=?", (group,)).fetchone():
                raise ValueError("群组不存在")
            if grant:
                db.execute("""INSERT INTO group_books(group_id,book,role) VALUES(?,?,?)
                    ON CONFLICT(group_id,book) DO UPDATE SET role=excluded.role""", (group, book, role))
            else:
                db.execute("DELETE FROM group_books WHERE group_id=? AND book=?", (group, book))

    def enable(self, member, enabled):
        with closing(self.connect()) as db, db:
            if not db.execute("UPDATE members SET enabled=? WHERE id=?", (int(enabled), member)).rowcount:
                raise ValueError("成员不存在")
            db.execute("DELETE FROM sessions WHERE member=?", (member,))

    def grant(self, member, book, role):
        if role not in {"view", "edit", "remove"}:
            raise ValueError("请选择查看或编辑权限")
        with closing(self.connect()) as db, db:
            if not db.execute("SELECT 1 FROM members WHERE id=?", (member,)).fetchone():
                raise ValueError("成员不存在")
            db.execute("DELETE FROM book_grants WHERE member=? AND book=?", (member, book))
            if role != "remove":
                db.execute("INSERT INTO book_grants VALUES(?,?,?)", (member, book, role))

    def grants(self, member, *, direct_only=False):
        with closing(self.connect()) as db:
            grants = dict(db.execute("SELECT book,role FROM book_grants WHERE member=?", (member,)))
            if not direct_only:
                for row in db.execute("""SELECT g.book,g.role FROM group_books g JOIN enrollments e ON e.group_id=g.group_id
                    JOIN members m ON m.name=e.name WHERE m.id=? AND m.enabled=1""", (member,)):
                    if grants.get(row["book"]) != "edit":
                        grants[row["book"]] = row["role"]
            return grants
