#!/usr/bin/env python3
"""Übersetzungsstatus der deutschen Python-Doku als Dashboard.

Rechnet wie translations.python.org: Die PO-Dateien eines Branches werden per
msgmerge gegen frisch aus CPython erzeugte POT-Dateien abgeglichen und mit
potodo nach Wörtern gezählt.

  core    = bugs.po, tutorial/*, builtins/functions.po
  overall = gesamte Dokumentation
  (+x %)  = Veränderung gegenüber dem Stand vor 30 Tagen

Zwei Schritte:

  messen  Ergebnis für eine Version als JSON schreiben
  seite   aus allen JSON-Dateien eine HTML-Seite (eine Kachel je Version)
          und eine Markdown-Zusammenfassung erzeugen
"""

import argparse
import datetime as dt
import html
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from potodo import potodo
from potodo.arguments_handling import Filters

CORE_EXCLUDES = ['**/*', '!bugs.po', '!tutorial/*', '!builtins/functions.po']


def _zaehlen(po_wurzel: Path, pot_pfad: Path) -> tuple[float, float]:
    """Gibt (core, overall) in Prozent zurück."""
    with tempfile.TemporaryDirectory() as merge_dir:
        projekt = potodo.merge_and_scan_paths(
            [po_wurzel], pot_path=pot_pfad, merge_path=Path(merge_dir), api_url=''
        )
        overall = projekt.completion
        projekt.filter(
            filters=Filters(False, True, 0, 100, False, False), exclude=CORE_EXCLUDES
        )
        core = projekt.completion
    return core, overall


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ['git', '-C', str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def messen(args: argparse.Namespace) -> None:
    if args.fehlt:
        ergebnis = {'version': args.version, 'fehlt': True,
                    'cpython_ref': args.cpython_ref, 'cpython_commit': '',
                    'zeitpunkt': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
        Path(args.out).write_text(json.dumps(ergebnis, indent=2), encoding='utf-8')
        print(json.dumps(ergebnis, indent=2))
        return
    repo = Path(args.uebersetzung).resolve()
    pot = Path(args.pot).resolve()
    core, overall = _zaehlen(repo, pot)

    # Stand vor 30 Tagen: alten Commit in ein temporäres Verzeichnis entpacken
    alt_core = alt_overall = None
    commit_alt = _git(repo, 'rev-list', '-1', '--before=30 days ago', 'HEAD')
    if commit_alt:
        with tempfile.TemporaryDirectory() as tmp:
            archiv = subprocess.run(
                ['git', '-C', str(repo), 'archive', commit_alt],
                check=True, capture_output=True,
            ).stdout
            subprocess.run(['tar', '-x', '-C', tmp], input=archiv, check=True)
            alt_core, alt_overall = _zaehlen(Path(tmp), pot)

    ergebnis = {
        'version': args.version,
        'cpython_ref': args.cpython_ref,
        'cpython_commit': args.cpython_commit,
        'commit': _git(repo, 'rev-parse', '--short', 'HEAD'),
        'core': core,
        'overall': overall,
        'core_change': None if alt_core is None else core - alt_core,
        'overall_change': None if alt_overall is None else overall - alt_overall,
        'zeitpunkt': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
    }
    Path(args.out).write_text(json.dumps(ergebnis, indent=2), encoding='utf-8')
    print(json.dumps(ergebnis, indent=2))


def _version_key(v: str) -> tuple[int, ...]:
    return tuple(int(t) for t in v.split('.') if t.isdigit())


def _prozent(wert: float) -> str:
    return f'{wert:.2f}%'


def _aenderung(wert: float | None) -> str:
    if wert is None or round(wert, 2) == 0:
        return ''
    return f' ({"+" if wert > 0 else ""}{wert:.2f}%)'


def _balken_html(name: str, wert: float, aenderung: float | None) -> str:
    return (
        '<div class="zeile">'
        f'<div class="balken"><div class="fuellung" style="width:{wert:.2f}%"></div></div>'
        f'<div class="wert">{name}: {_prozent(wert)}'
        f'<span class="plus">{html.escape(_aenderung(aenderung))}</span></div>'
        '</div>'
    )


SEITE = """<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Übersetzungsstatus – Deutsch</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         margin: 2rem auto; max-width: 960px; padding: 0 1rem; color: #222; }}
  h1 {{ font-size: 1.5rem; }}
  .raster {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 1rem; }}
  .kachel {{ border: 1px solid #ddd; border-radius: 8px; padding: 1rem; }}
  .leer {{ color: #999; }}
  .kachel h2 {{ font-size: 1.15rem; margin: 0 0 .2rem; }}
  .unter {{ color: #666; font-size: .85rem; margin-bottom: .8rem; }}
  .zeile {{ margin: .5rem 0; }}
  .balken {{ background: #e9ecef; border-radius: 4px; height: 10px; overflow: hidden; }}
  .fuellung {{ background: #2e9e44; height: 100%; }}
  .wert {{ font-size: .9rem; margin-top: .2rem; }}
  .plus {{ color: #2e9e44; }}
  .legende {{ color: #555; font-size: .85rem; margin-top: 2rem; }}
</style>
</head>
<body>
<h1>Übersetzungsstatus der deutschen Python-Dokumentation</h1>
<div class="raster">
{kacheln}
</div>
<div class="legende">
<p><b>core</b>: Tutorial, Built-in Functions und Dealing with Bugs (Voraussetzung für den
Sprachumschalter auf docs.python.org). <b>overall</b>: gesamte Dokumentation.
Werte in Klammern: Veränderung der letzten 30 Tage in Prozentpunkten.</p>
<p>Gemessen wie auf translations.python.org: Abgleich gegen die aktuellen
CPython-Quellen des jeweiligen Branches, gezählt nach Wörtern.
Stand: {stand}.</p>
</div>
</body>
</html>
"""


def seite(args: argparse.Namespace) -> None:
    daten = [json.loads(Path(f).read_text(encoding='utf-8')) for f in args.json]
    daten.sort(key=lambda d: _version_key(d['version']), reverse=True)

    kacheln = []
    for d in daten:
        if d.get('fehlt'):
            kacheln.append(
                '<div class="kachel leer">'
                f'<h2>Python {html.escape(d["version"])}</h2>'
                '<div class="unter">Branch im Übersetzungs-Repo noch nicht angelegt</div>'
                + _balken_html('core', 0, None) + _balken_html('overall', 0, None)
                + '</div>'
            )
            continue
        kacheln.append(
            '<div class="kachel">'
            f'<h2>Python {html.escape(d["version"])}</h2>'
            f'<div class="unter">gemessen gegen CPython {html.escape(d["cpython_ref"])}'
            f' ({html.escape(d.get("cpython_commit") or "")}), Übersetzung {html.escape(d["commit"])}</div>'
            + _balken_html('core', d['core'], d['core_change'])
            + _balken_html('overall', d['overall'], d['overall_change'])
            + '</div>'
        )
    stand = dt.datetime.now(dt.timezone.utc).strftime('%d.%m.%Y %H:%M UTC')
    Path(args.out).write_text(
        SEITE.format(kacheln='\n'.join(kacheln), stand=stand), encoding='utf-8'
    )

    if args.svg:
        Path(args.svg).write_text(_svg(daten, stand), encoding='utf-8')

    if args.summary:
        zeilen = ['## Übersetzungsstatus Deutsch', '',
                  '| Version | core | overall | gemessen gegen |',
                  '|---|---|---|---|']
        for d in daten:
            if d.get('fehlt'):
                zeilen.append(f'| **{d["version"]}** | – | – | Branch noch nicht angelegt |')
                continue
            zeilen.append(
                f'| **{d["version"]}** '
                f'| {_balken_text(d["core"])} {_prozent(d["core"])}{_aenderung(d["core_change"])} '
                f'| {_balken_text(d["overall"])} {_prozent(d["overall"])}{_aenderung(d["overall_change"])} '
                f'| CPython `{d["cpython_ref"]}` |'
            )
        zeilen += ['', f'Stand: {stand}. Die Seite mit den Kacheln liegt als Artefakt '
                   '`status-dashboard` am Lauf.']
        with open(args.summary, 'a', encoding='utf-8') as f:
            f.write('\n'.join(zeilen) + '\n')


GRUEN, GRAU, TEXT, BLASS = '#2e9e44', '#e9ecef', '#24292f', '#8c959f'
K_BREITE, K_HOEHE, ABSTAND = 300, 150, 16


def _svg(daten: list[dict], stand: str) -> str:
    """Kacheln als SVG – hell hinterlegt, damit es auch im Dark Mode lesbar ist."""
    breite = len(daten) * K_BREITE + (len(daten) + 1) * ABSTAND
    hoehe = K_HOEHE + 2 * ABSTAND + 22
    t = lambda x: html.escape(str(x))
    teile = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{breite}" height="{hoehe}" '
        f'viewBox="0 0 {breite} {hoehe}" role="img" aria-label="Übersetzungsstatus Deutsch">',
        '<style>text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif}</style>',
        f'<rect width="{breite}" height="{hoehe}" rx="10" fill="#ffffff"/>',
    ]
    for i, d in enumerate(daten):
        x, y = ABSTAND + i * (K_BREITE + ABSTAND), ABSTAND
        fehlt = d.get('fehlt')
        farbe = BLASS if fehlt else TEXT
        teile.append(f'<rect x="{x}" y="{y}" width="{K_BREITE}" height="{K_HOEHE}" rx="8" '
                     f'fill="#ffffff" stroke="#d0d7de"/>')
        teile.append(f'<text x="{x+16}" y="{y+30}" font-size="18" font-weight="600" '
                     f'fill="{farbe}">Python {t(d["version"])}</text>')
        if fehlt:
            unter = 'Branch noch nicht angelegt'
        else:
            unter = f'gegen CPython {d["cpython_ref"]}'
        teile.append(f'<text x="{x+16}" y="{y+50}" font-size="12" fill="{BLASS}">{t(unter)}</text>')
        for j, name in enumerate(('core', 'overall')):
            wert = 0 if fehlt else d[name]
            by = y + 70 + j * 38
            bb = K_BREITE - 32
            teile.append(f'<rect x="{x+16}" y="{by}" width="{bb}" height="10" rx="4" fill="{GRAU}"/>')
            if wert > 0:
                teile.append(f'<rect x="{x+16}" y="{by}" width="{bb*wert/100:.1f}" height="10" '
                             f'rx="4" fill="{GRUEN}"/>')
            if fehlt:
                label = f'{name}: –'
                plus = ''
            else:
                label = f'{name}: {_prozent(wert)}'
                plus = _aenderung(d[name + '_change'])
            teile.append(f'<text x="{x+16}" y="{by+26}" font-size="13" fill="{farbe}">{t(label)}'
                         f'<tspan fill="{GRUEN}">{t(plus)}</tspan></text>')
    teile.append(f'<text x="{ABSTAND}" y="{hoehe-12}" font-size="11" fill="{BLASS}">'
                 f'Stand: {t(stand)} · Werte in Klammern: Veränderung der letzten 30 Tage · '
                 f'gerechnet wie translations.python.org</text>')
    teile.append('</svg>')
    return '\n'.join(teile)


def _balken_text(wert: float, breite: int = 20) -> str:
    voll = round(wert / 100 * breite)
    return '█' * voll + '░' * (breite - voll)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='befehl', required=True)

    m = sub.add_parser('messen', help='eine Version messen')
    m.add_argument('--version', required=True)
    m.add_argument('--fehlt', action='store_true',
                   help='Branch existiert noch nicht: Platzhalter-Kachel schreiben')
    m.add_argument('--pot', help='Verzeichnis mit den POT-Dateien (Doc/build/gettext)')
    m.add_argument('--uebersetzung', help='Git-Checkout des Übersetzungs-Branches')
    m.add_argument('--cpython-ref', required=True)
    m.add_argument('--cpython-commit', default='')
    m.add_argument('--out', required=True)
    m.set_defaults(func=messen)

    s = sub.add_parser('seite', help='Dashboard-Seite erzeugen')
    s.add_argument('json', nargs='+')
    s.add_argument('--out', required=True)
    s.add_argument('--svg', help='zusätzlich ein SVG-Bild (z. B. für die README) schreiben')
    s.add_argument('--summary', default=os.environ.get('GITHUB_STEP_SUMMARY'))
    s.set_defaults(func=seite)

    args = parser.parse_args()
    args.func(args)


if __name__ == '__main__':
    sys.exit(main())
