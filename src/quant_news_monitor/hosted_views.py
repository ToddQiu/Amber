"""Server-rendered account forms, available before the workbench loads."""
from html import escape
from urllib.parse import urlencode

from .desktop_release import desktop_release_metadata

DESKTOP_DOWNLOAD_URL = "/downloads/STock-Setup-1.2.0-x64.exe"


def desktop_download(sidebar=False):
    release = desktop_release_metadata()
    url = release["download_path"]
    version = release["version"]
    icon = ('<svg width="20" height="20" viewBox="0 0 24 24" fill="none" '
            'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            'stroke-linejoin="round" aria-hidden="true">'
            '<path d="M12 3v12m-5-5 5 5 5-5M5 16v5h14v-5"/></svg>')
    variant = "sidebar-download" if sidebar else "signin-download"
    return (f'<div class="desktop-download {variant}"><a href="{e(url)}" download>'
            f'{icon}<span>下载桌面版</span></a><small>Windows 10/11 · 64 位 · v{e(version)}</small></div>')


def e(value):
    return escape(str(value), quote=True)


def field(label, name, kind="text", *, complete="off", extra=""):
    return (f'<label>{label}<input name="{name}" type="{kind}" autocomplete="{complete}" '
            f'required {extra}></label>')


def button(action, caption, hidden=None):
    values = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k,v in (hidden or {}).items())
    return f'<form method="post" action="/account/{action}">{values}<button>{caption}</button></form>'


def page(title, body, *, signed=False, message="", signin=False):
    nav = '<a href="/">工作台</a>' if signed else ""
    notice = f'<p role="alert">{e(message)}</p>' if message else ""
    if signin:
        return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{e(title)} · STock</title><link rel="stylesheet" href="/account/style.css">'
                '<link rel="stylesheet" href="/account/desktop.css"></head>'
                '<body class="signin-page"><main class="signin-main">'
                f'{LOGIN_BRAND}<h1 class="signin-title">{e(title)}</h1>{notice}{body}</main></body></html>')
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{e(title)} · STock</title><link rel="stylesheet" href="/account/style.css">'
            f'<header><b>STock</b>{nav}</header><main><h1>{e(title)}</h1>{notice}{body}</main></html>')


# The same outlined wordmark used by the workbench, independent of installed fonts.
LOGIN_BRAND = '''<svg class="signin-brand" role="img" aria-label="STock" width="328" height="90" viewBox="0 0 164 45" fill="currentColor">
<path d="M34 15H23.2C22.8 12.1 21 10.8 17.8 10.8C14.2 10.8 12.6 12.1 12.6 14.5C12.6 16.7 14.9 17.5 21.6 19C30 20.9 35 24.2 35 31.5C35 39.3 28.8 43.9 17.8 43.9C7.4 43.9 1.4 39.2.7 31.2H11.5C12.2 34.3 14.5 35.6 18.2 35.6C21.8 35.6 23.7 34.2 23.7 31.8C23.7 29.4 21.5 28.5 15.3 27.2C6.5 25.2 1.4 22.5 1.4 15C1.4 7 8.2 2.1 17.9 2.1C27.2 2.1 33.2 6.7 34 15Z"/>
<path d="M36.3 3.5H69.9V12.7H58.9V42.9H47.1V12.7H36.3Z"/>
<path fill-rule="evenodd" d="M82 11.5C92.6 11.5 98.2 17.7 98.2 27.6S92.6 43.7 82 43.7S65.9 37.3 65.9 27.6S71.7 11.5 82 11.5ZM82 20.5C78.3 20.5 77.1 23.3 77.1 27.6S78.3 34.9 82 34.9S86.8 32.1 86.8 27.6S85.6 20.5 82 20.5Z"/>
<path d="M128.8 23.8H118.5C118 21.6 116.5 20.4 114.2 20.4C110.9 20.4 109.5 23.1 109.5 27.6S111 34.9 114.2 34.9C116.8 34.9 118.2 33.4 118.6 31.1H129C127.8 39.3 122.6 43.7 114 43.7C104.2 43.7 98.4 37.3 98.4 27.6S104.5 11.5 114 11.5C122.7 11.5 127.8 15.8 128.8 23.8Z"/>
<path d="M131.1 1.1H142V24.1L149.9 12.1H162.3L152.3 25.2L163 42.9H149.9L143.2 32L142 33.5V42.9H131.1Z"/>
</svg>'''


def signin(activation=False, error="", *, code="", ticket=""):
    if activation:
        fields = (field("邀请码（账号 ID）","code",complete="username",extra=f'maxlength="80" value="{e(code)}"')
                  + f'<input type="hidden" name="ticket" value="{e(ticket)}">'
                  + field("设置密码（至少 12 个字符）","password","password",complete="new-password",extra='minlength="12" maxlength="256"'))
        hint = '' if code else '<p>首次激活请打开管理员发给你的个人激活链接。</p>'
        return page("激活邀请", f'{hint}<form method="post" action="/account/activate">{fields}<button>激活并登录</button></form>'
                    '<a href="/account/login">返回登录</a><script src="/account/activate.js"></script>',message=error)
    fields = field("账号 ID","name",complete="username",extra='maxlength="80"') + field("密码","password","password",complete="current-password",extra='maxlength="256"')
    return page("登录 STock", f'<form method="post" action="/account/login">{fields}<button>登录</button></form>'
                + desktop_download(), message=error, signin=True)


def group_select(groups, selected=None):
    options = '<option value="">未分组</option>'
    for group in groups:
        active = " selected" if group["id"] == selected else ""
        options += f'<option value="{group["id"]}"{active}>{e(group["name"])}</option>'
    return f'<label>群组<select name="group">{options}</select></label>'


def member_group_form(groups, member):
    return ('<form class="grant" method="post" action="/account/group/member">'
            f'<input type="hidden" name="name" value="{e(member["name"])}">'
            +group_select(groups,member["group_id"])+'<button>保存分组</button></form>')


def group_settings(accounts, groups, names):
    body = '<section><h2>群组与共享持仓</h2>'
    for group in groups:
        gid = group["id"]
        shared = accounts.group_books(gid)
        body += f'<details><summary><b>{e(group["name"])}</b> · {sum(k in names for k in shared)} 个共享组合</summary>'
        for key,role in shared.items():
            if key in names:
                caption, alternate = ("可编辑","view") if role=="edit" else ("只读","edit")
                body += ('<div class="row"><span>'+e(names[key])+' · '+caption+'</span>'
                         +button("group/share","改为只读" if role=="edit" else "允许编辑",{"group":gid,"book":key,"role":alternate})
                         +button("group/unshare","取消共享",{"group":gid,"book":key})+'</div>')
        opts = ''.join(f'<option value="{e(k)}">{e(v)}</option>' for k,v in names.items() if k not in shared)
        if opts:
            body += (f'<form class="grant" method="post" action="/account/group/share"><input type="hidden" name="group" value="{gid}">'
                     f'<label>组合<select name="book">{opts}</select></label><label>权限<select name="role">'
                     '<option value="view">只读</option><option value="edit">可编辑</option></select></label><button>共享组合</button></form>')
        body += ('<details><summary>移除群组</summary><p>成员将变为未分组，并失去此群组的共享权限。</p>'
                 +button("group/remove","确认移除群组",{"group":gid})+'</details></details>')
    return (body+'<form class="grant" method="post" action="/account/group/create">'
            +field("新群组名称","name",extra='maxlength="60"')+'<button>添加群组</button></form></section>')


def all_holdings(workspaces):
    sections = []
    for account, books, workspace in workspaces:
        section = [f'<section><h2>{e(account)}</h2>']
        if not books:
            section.append('<p>暂无组合</p>')
        for book in books:
            positions = book.get("positions", [])
            section.append(f'<details><summary>{e(book["name"])} · {len(positions)} 项持仓</summary>')
            link = '/account/shared?' + urlencode({'book': book['id'], 'workspace': workspace})
            section.append(f'<p><a href="{e(link)}">打开组合工作台 · 查看与编辑</a></p>')
            if positions:
                section.append('<table><thead><tr><th>市场</th><th>代码</th><th>标的</th><th>数量</th><th>成本价</th><th>币种</th></tr></thead><tbody>')
                for position in positions:
                    cells = (position.get(k) for k in ("market", "symbol", "name", "quantity", "average_cost", "currency"))
                    section.append('<tr>' + ''.join(f'<td>{e(v) if v is not None else "—"}</td>' for v in cells) + '</tr>')
                section.append('</tbody></table>')
            else:
                section.append('<p>暂无持仓</p>')
            section.append('</details>')
        sections.append(''.join(section) + '</section>')
    return page("所有持仓", ''.join(sections), signed=True)


def account_page(accounts, books, user, *, initial_password="", invited_name="", message=""):
    names = {b["id"]:b["name"] for b in books}
    body = ""
    if user == "stock":
        body += '<a href="/account/holdings">查看所有持仓</a>'
        members = accounts.members()
        groups = accounts.groups()
        group_names = {g["id"]:g["name"] for g in groups}
        if initial_password:
            body += (f'<section><h2>邀请码（账号 ID）</h2><output>{e(invited_name)}</output>'
                     f'<label>登录密码<input type="text" readonly value="{e(initial_password)}"></label>'
                     '<p>请私发给本人，首次登录须在 72 小时内完成。</p></section>')
        body += group_settings(accounts, groups, names)
        body += '<section><h2>邀请成员</h2><form class="grant" method="post" action="/account/invite">' + field("受邀账号","name",extra='maxlength="80"') + group_select(groups) + '<button>生成邀请码</button></form>'
        for pending in accounts.invites():
            body += ('<details><summary>'+e(pending["display_name"])+' · '+e(group_names.get(pending["group_id"],"未分组"))
                     +' · 待首次登录</summary>'+member_group_form(groups,pending)+'<div class="row">'
                     +button("invite","重发登录密码",{"name":pending["display_name"],"group":pending["group_id"] or ""})
                     +button("revoke","撤销邀请",{"name":pending["name"]})+'</div></details>')
        body += '</section><section><h2>成员与组合权限</h2>'
        if not members:
            body += '<p>暂无已激活成员</p>'
        for m in members:
            mid = e(m["id"])
            body += ('<details><summary><b>'+e(m["display_name"])+'</b> · '+e(group_names.get(m["group_id"],"未分组"))
                     +(' · 已停用' if not m["enabled"] else '')+'</summary>'+member_group_form(groups,m)
                     +button("enable","停用账号" if m["enabled"] else "启用账号",{"member":mid,"enabled":"0" if m["enabled"] else "1"}))
            grants = accounts.grants(m["id"], direct_only=True)
            for key,role in grants.items():
                if key in names:
                    body += '<div class="row"><span>'+e(names[key])+(' · 可编辑' if role=="edit" else ' · 只读')+'</span>'+button("grant","取消授权",{"member":mid,"book":key,"role":"remove"})+'</div>'
            opts = ''.join(f'<option value="{e(k)}">{e(v)}</option>' for k,v in names.items())
            if opts and m["enabled"]:
                body += (f'<form class="grant" method="post" action="/account/grant"><input type="hidden" name="member" value="{mid}">'
                         f'<label>组合<select name="book">{opts}</select></label><label>权限<select name="role">'
                         '<option value="view">只读</option><option value="edit">可编辑</option></select></label><button>保存个人授权</button></form>')
            body += '</details>'
        body += '</section>'
    else:
        body += '<section><h2>授权给我的组合</h2>'
        shown = [(key,role) for key,role in accounts.grants(user).items() if key in names]
        for key,role in shown:
            body += f'<div class="row"><a href="/account/shared?book={e(key)}">{e(names[key])}</a><span>{"可编辑" if role=="edit" else "只读"}</span></div>'
        if not shown:
            body += '<p>暂未获授其他组合。<a href="/">打开个人工作台</a></p>'
        body += ('</section><details><summary>修改密码</summary><form method="post" action="/account/password">'
                 +field("当前密码","current","password",complete="current-password",extra='maxlength="256"')
                 +field("新密码","new","password",complete="new-password",extra='minlength="12" maxlength="256"')
                 +'<button>保存新密码</button></form></details>')
    return page("admin · 账号管理" if user=="stock" else "我的账号",body+button("logout","退出登录"),signed=True,message=message)
