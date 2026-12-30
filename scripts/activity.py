"""Gera a faixa de atividade e o resumo dos READMEs com dados públicos do GitHub.

Usa só a biblioteca padrão. Em caso de erro, nada é sobrescrito.

    GITHUB_TOKEN=... python scripts/activity.py
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path("assets/generated")
LOGIN = "bruninn-alt"
API = "https://api.github.com/graphql"
START, END = "<!-- atividade:inicio -->", "<!-- atividade:fim -->"

CALENDAR_QUERY = """query($login:String!){ user(login:$login){ login contributionsCollection{
  contributionCalendar{ totalContributions weeks{ contributionDays{ date weekday contributionCount } } } } } }"""
REPOS_QUERY = """query($login:String!,$after:String){ user(login:$login){ login
  repositories(first:50, after:$after, ownerAffiliations:OWNER, privacy:PUBLIC, isFork:false){
    pageInfo{ hasNextPage endCursor }
    nodes{ name isArchived languages(first:100){ edges{ size node{ name } } } } } } }"""

THEMES = {
    "dark": {"empty": "#1c222b", "levels": ["#5c2a33", "#9a3642", "#d6475a", "#ff5361"],
             "cursor": "#ff5361", "pulse": "#f5f7fa", "halo": "#0d1117"},
    "light": {"empty": "#e6eaef", "levels": ["#f0c3ca", "#dc8492", "#c4445a", "#b51228"],
              "cursor": "#b51228", "pulse": "#111820", "halo": "#ffffff"},
}
CELL, GAP, PAD = 13, 3, 10
STEP = CELL + GAP


class ActivityError(RuntimeError):
    """Falha que deve preservar a última saída íntegra."""


# ---------- Dados ----------

def graphql(query: str, variables: dict, token: str, opener=urllib.request.urlopen) -> dict:
    request = urllib.request.Request(
        API, data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "profile-activity"},
    )
    try:
        with opener(request, timeout=20) as response:
            payload = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        reason = "limite de uso da API" if exc.code in (403, 429) else "resposta HTTP inesperada"
        raise ActivityError(f"{reason} ({exc.code})") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ActivityError(f"falha de rede ({type(exc).__name__})") from None
    except ValueError:
        raise ActivityError("resposta não é JSON") from None
    # O GraphQL devolve erros também com HTTP 200.
    if payload.get("errors"):
        kinds = sorted({str(e.get("type", "desconhecido")) for e in payload["errors"]})
        raise ActivityError("erro GraphQL: " + ", ".join(kinds))
    user = (payload.get("data") or {}).get("user")
    if not user or str(user.get("login", "")).lower() != variables["login"].lower():
        raise ActivityError("login ausente ou diferente do esperado")
    return user


def parse_calendar(user: dict) -> list[tuple[date, int]]:
    """Dias em ordem, sem lacunas nem repetições. As datas são as devolvidas pelo calendário."""
    try:
        weeks = user["contributionsCollection"]["contributionCalendar"]["weeks"]
        days = [(date.fromisoformat(d["date"]), int(d["contributionCount"]))
                for week in weeks for d in week["contributionDays"]]
    except (KeyError, TypeError, ValueError):
        raise ActivityError("calendário em formato inesperado") from None
    if not days:
        raise ActivityError("calendário vazio")
    if any(count < 0 for _, count in days):
        raise ActivityError("contagem negativa")
    for (previous, _), (current, _) in zip(days, days[1:]):
        if current - previous != timedelta(days=1):
            raise ActivityError("datas repetidas, fora de ordem ou com lacuna")
    if not 300 <= len(days) <= 372:
        raise ActivityError(f"intervalo inesperado: {len(days)} dias")
    return days


def fetch_languages(login: str, token: str, call=graphql) -> dict[str, int]:
    """Soma bytes por linguagem, sem forks, arquivados e o repositório de perfil."""
    totals: dict[str, int] = {}
    after = None
    while True:
        page = call(REPOS_QUERY, {"login": login, "after": after}, token)["repositories"]
        for repo in page["nodes"]:
            if repo["isArchived"] or repo["name"].lower() == login.lower():
                continue
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                totals[name] = totals.get(name, 0) + int(edge["size"])
        info = page["pageInfo"]
        if not info["hasNextPage"]:
            return totals
        if not info["endCursor"] or info["endCursor"] == after:
            raise ActivityError("paginação inconsistente")
        after = info["endCursor"]


def streaks(days: list[tuple[date, int]]) -> tuple[int, int]:
    """(atual, maior na janela). Um dia corrente ainda zerado não encerra a sequência."""
    longest = run = 0
    for _, count in days:
        run = run + 1 if count else 0
        longest = max(longest, run)
    tail = days[:-1] if days and days[-1][1] == 0 else days
    current = 0
    for _, count in reversed(tail):
        if not count:
            break
        current += 1
    return current, longest


def shares(languages: dict[str, int], top: int = 5) -> list[tuple[str | None, float]]:
    """Percentuais sobre o total de bytes. None agrupa as demais linguagens."""
    total = sum(languages.values())
    if not total:
        return []
    ordered = sorted(languages.items(), key=lambda item: (-item[1], item[0]))
    result = [(name, 100 * size / total) for name, size in ordered[:top]]
    rest = sum(size for _, size in ordered[top:])
    return result + ([(None, 100 * rest / total)] if rest else [])


# ---------- Arte ----------

def columns(days: list[tuple[date, int]]) -> list[tuple[int, int, date, int]]:
    """(coluna, linha, data, contagem). Semanas começam no domingo, como no calendário."""
    first = days[0][0]
    offset = (first.weekday() + 1) % 7
    return [((i + offset) // 7, (i + offset) % 7, day, count) for i, (day, count) in enumerate(days)]


def level(count: int, peak: int) -> int:
    return 0 if not count else min(4, 1 + (4 * count - 1) // max(peak, 4))


def centre(col: int, row: int) -> tuple[float, float]:
    return PAD + col * STEP + CELL / 2, PAD + row * STEP + CELL / 2


def route(cells: list[tuple[int, int, date, int]]) -> tuple[list[tuple[float, float]], list[tuple[int, int, int]]]:
    """Caminho em ângulos retos que cruza a faixa e passa pelos dias com atividade."""
    active = [(c, r) for c, r, _, count in cells if count]
    stride = max(1, -(-len(active) // 26))
    stops = active[::stride]
    last = max(c for c, *_ in cells)
    points, marks, col, row = [(0, 3)], [], 0, 3
    # Sem atividade próxima, o percurso alterna entre as bordas para formar o labirinto.
    guide = [(c, 1 if (c // 6) % 2 else 5) for c in range(6, last, 6) if all(abs(c - s[0]) > 3 for s in stops)]
    for target in sorted([(c, r, 1) for c, r in stops] + [(c, r, 0) for c, r in guide]):
        c, r, is_stop = target
        if c != col:
            points.append((c, row))
        if r != row:
            points.append((c, r))
        if is_stop:
            marks.append((c, r, len(points) - 1))
        col, row = c, r
    if col != last:
        points.append((last, row))
    return [centre(c, r) for c, r in points], marks


def svg(days: list[tuple[date, int]], theme: str, lang: str, animated: bool) -> str:
    colors = THEMES[theme]
    cells = columns(days)
    peak = max(count for _, count in days)
    width = 2 * PAD + (max(c for c, *_ in cells) + 1) * STEP - GAP
    height = 2 * PAD + 7 * STEP - GAP
    total = sum(count for _, count in days)
    begin, end = days[0][0], days[-1][0]
    if lang == "pt":
        title = "Faixa de contribuições no GitHub"
        desc = (f"{total} contribuições públicas entre {fmt(begin, lang)} e {fmt(end, lang)}. "
                "Cada coluna é uma semana e cada linha, um dia. Vermelho mais forte indica mais atividade.")
    else:
        title = "GitHub contribution strip"
        desc = (f"{total} public contributions from {fmt(begin, lang)} to {fmt(end, lang)}. "
                "Each column is a week and each row is a day. Stronger red means more activity.")
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" '
             f'height="{height}" role="img" aria-labelledby="t d"><title id="t">{title}</title><desc id="d">{desc}</desc>']
    if animated:
        parts.append("<style>@media (prefers-reduced-motion:reduce){.m{display:none}}</style>")
    for col, row, _, count in cells:
        fill = ([colors["empty"]] + colors["levels"])[level(count, peak)]
        parts.append(f'<rect x="{PAD + col * STEP}" y="{PAD + row * STEP}" width="{CELL}" height="{CELL}" rx="3" fill="{fill}"/>')
    if animated:
        parts.append(motion(cells, colors))
    return "".join(parts) + "</svg>\n"


def motion(cells: list[tuple[int, int, date, int]], colors: dict) -> str:
    points, marks = route(cells)
    path = "M" + "L".join(f"{x:g} {y:g}" for x, y in points)
    lengths = [0.0]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        lengths.append(lengths[-1] + abs(x1 - x0) + abs(y1 - y0))
    total = lengths[-1] or 1
    seconds, laps = 14, 3
    timing = f'dur="{seconds}s" repeatCount="{laps}"'
    out = [f'<g class="m"><path d="{path}" fill="none" stroke="{colors["cursor"]}" stroke-width="2" '
           f'stroke-linejoin="round" stroke-dasharray="70 {total:g}" stroke-dashoffset="70" opacity="0">'
           f'<animate attributeName="stroke-dashoffset" values="70;{-total:g}" {timing}/>'
           f'<set attributeName="opacity" to=".55" begin="0s" dur="{seconds * laps}s"/></path>']
    for col, row, index in marks:
        x, y = centre(col, row)
        at = min(0.94, lengths[index] / total)
        near, after = max(0.0, at - 0.004), at + 0.05
        out.append(f'<rect x="{x - CELL / 2 - 2:g}" y="{y - CELL / 2 - 2:g}" width="{CELL + 4}" height="{CELL + 4}" rx="5" '
                   f'fill="none" stroke="{colors["pulse"]}" stroke-width="1.5" opacity="0">'
                   f'<animate attributeName="opacity" values="0;0;1;0;0" keyTimes="0;{near:.4f};{at + 0.0005:.4f};{after:.4f};1" {timing}/></rect>')
    for delay in (0.05, 0.1):
        out.append(f'<circle r="3" fill="{colors["pulse"]}" stroke="{colors["halo"]}" stroke-width="1" opacity="0">'
                   f'<animateMotion path="{path}" calcMode="linear" keyPoints="0;0;{1 - delay:g}" keyTimes="0;{delay:g};1" {timing}/>'
                   f'<animate attributeName="opacity" values="0;0;1;1;0" keyTimes="0;{delay:g};{delay + .01:g};.97;1" {timing}/></circle>')
    out.append(f'<path d="M0-7 7 0 0 7-7 0Z" fill="{colors["cursor"]}" stroke="{colors["halo"]}" stroke-width="1.5" opacity="0">'
               f'<animateMotion path="{path}" {timing}/>'
               f'<animate attributeName="opacity" values="0;1;1;0" keyTimes="0;.01;.97;1" {timing}/></path></g>')
    return "".join(out)


# ---------- Texto ----------

def fmt(day: date, lang: str) -> str:
    if lang == "pt":
        return day.strftime("%d/%m/%Y")
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    return f"{months[day.month - 1]} {day.day}, {day.year}"


def percent(value: float, lang: str) -> str:
    text = "<0.1%" if 0 < value < 0.05 else f"{value:.1f}%"
    return text.replace(".", ",") if lang == "pt" else text


def summary(days: list[tuple[date, int]], languages: dict[str, int], lang: str) -> str:
    total = sum(count for _, count in days)
    active = sum(1 for _, count in days if count)
    current, longest = streaks(days)
    begin, end = fmt(days[0][0], lang), fmt(days[-1][0], lang)
    pt = lang == "pt"

    def many(value: int, one: str, other: str) -> str:
        return f"{value} {one if value == 1 else other}"

    if pt:
        head = (f"**{many(total, 'contribuição pública', 'contribuições públicas')}** em {many(active, 'dia', 'dias')}, "
                f"de {begin} a {end}. Sequência atual: **{many(current, 'dia', 'dias')}**. "
                f"Maior sequência no período: **{many(longest, 'dia', 'dias')}**.")
    else:
        head = (f"**{many(total, 'public contribution', 'public contributions')}** on {many(active, 'day', 'days')}, "
                f"{begin} to {end}. Current streak: **{many(current, 'day', 'days')}**. "
                f"Longest streak in this period: **{many(longest, 'day', 'days')}**.")
    parts = [head]
    items = shares(languages)
    if items:
        other = "Outras" if pt else "Other"
        line = " · ".join(f"{name or other} {percent(value, lang)}" for name, value in items)
        label = "Linguagens nos repositórios públicos" if pt else "Languages in public repositories"
        note = ("Percentual por tamanho do código, sem forks, arquivados e este perfil. Tamanho não mede proficiência."
                if pt else "Share by code size, excluding forks, archived repositories and this profile. Size does not measure proficiency.")
        parts.append(f"<details>\n<summary>{label}</summary>\n\n{line}\n\n<sub>{note}</sub>\n\n</details>")
    return "\n\n".join(parts)


def replace_block(text: str, block: str) -> str:
    if text.count(START) != 1 or text.count(END) != 1 or text.index(START) > text.index(END):
        raise ActivityError("marcadores de atividade ausentes ou repetidos no README")
    head, rest = text.split(START)
    return f"{head}{START}\n{block}\n{END}{rest.split(END)[1]}"


# ---------- Saída ----------

def fingerprint(days: list[tuple[date, int]], languages: dict[str, int]) -> dict:
    """Muda só com novos dados, nova semana ou alteração na sequência. O relógio não conta."""
    current, longest = streaks(days)
    return {
        "first_week": columns(days)[0][2].isoformat() if days[0][0].weekday() == 6 else days[0][0].isoformat(),
        "contributions": {day.isoformat(): count for day, count in days if count},
        "current_streak": current, "longest_streak": longest,
        "languages_bytes": dict(sorted(languages.items())),
    }


def build(root: Path, days: list[tuple[date, int]], languages: dict[str, int]) -> list[str]:
    """Escreve os arquivos se houver mudança real. Devolve os caminhos gravados."""
    data_file = root / OUT / "data.json"
    mark = fingerprint(days, languages)
    if data_file.exists():
        try:
            if json.loads(data_file.read_text("utf-8")).get("fingerprint") == mark:
                return []
        except ValueError:
            pass
    files: dict[Path, str] = {}
    for lang in ("pt", "en"):
        for theme in THEMES:
            files[OUT / f"activity-{lang}-{theme}.svg"] = svg(days, theme, lang, True)
            files[OUT / f"activity-{lang}-{theme}-static.svg"] = svg(days, theme, lang, False)
    for name, lang in (("README.md", "pt"), ("README.en.md", "en")):
        files[Path(name)] = replace_block((root / name).read_text("utf-8"), summary(days, languages, lang))
    files[OUT / "data.json"] = json.dumps(
        {"period": [days[0][0].isoformat(), days[-1][0].isoformat()], "fingerprint": mark}, ensure_ascii=False, indent=2) + "\n"
    # Tudo foi calculado antes da primeira gravação: um erro acima não deixa saída parcial.
    (root / OUT).mkdir(parents=True, exist_ok=True)
    for path, content in files.items():
        temporary = root / f"{path}.tmp"
        temporary.write_text(content, "utf-8", newline="\n")
        temporary.replace(root / path)
    return [path.as_posix() for path in files]


def last_valid(root: Path) -> str:
    try:
        return json.loads((root / OUT / "data.json").read_text("utf-8"))["period"][1]
    except (OSError, ValueError, KeyError, IndexError):
        return "nenhuma"


def main(root: Path = ROOT) -> int:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        print("GITHUB_TOKEN ausente. Nada foi alterado.", file=sys.stderr)
        return 1
    try:
        days = parse_calendar(graphql(CALENDAR_QUERY, {"login": LOGIN}, token))
        written = build(root, days, fetch_languages(LOGIN, token))
    except ActivityError as exc:
        print(f"Falha: {exc}. Saída anterior preservada. Última data válida: {last_valid(root)}.", file=sys.stderr)
        return 1
    print("\n".join(written) if written else "Sem mudanças.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
