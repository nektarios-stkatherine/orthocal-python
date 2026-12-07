"""Writes the St. Katherine church-year files, one per year.

Run by the scheduled job in .github/workflows/parish-church-year.yml, inside
orthocal's own Docker image, from the /orthocal folder:

    python parish/export_years.py

It asks orthocal (New Calendar, Slavic tradition: the OCA setting) for every
day of last year, this year and next year, and writes parish/data/<year>.json
in the shape the parish website's Calendar page reads:

    "2027-01-06": {"tone": 6, "fast": "free", "feast": "...", "rank": "great",
                   "saints": ["..."], "readings": ["Titus 2:11-14; 3:4-7", "..."]}

Readings: where orthocal's repository holds oca.org's own table for the year
(data/oca_raw/readings-<year>.json), those references are used, so oca.org
wins. Otherwise orthocal's calculated Epistle and Gospel are used.

Nothing here needs editing from year to year.
"""
import datetime as dt
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'orthocal.settings')

import django  # noqa: E402

django.setup()

from calendarium.liturgics import Day  # noqa: E402

OUT = os.path.join(HERE, 'data')

# orthocal's wording for the day's allowance, and the short word the website uses.
ALLOWANCE = {
    'Wine and Oil are Allowed': 'wineoil',
    'Fish, Wine and Oil are Allowed': 'fish',
    'Wine is Allowed': 'wine',
    'Wine, Oil and Caviar are Allowed': 'caviar',
    'Meat Fast': 'nomeat',
    'Strict Fast (Wine and Oil)': 'strict',
    'Strict Fast': 'strict',
    'Fast Free': 'free',
}


def fast_word(day):
    """none, free, fast, strict, wineoil, fish, wine, caviar or nomeat."""
    allowance = ALLOWANCE.get(day.fast_exception_desc, '')
    if allowance == 'free':
        return 'free'
    if int(day.fast_level) == 0:
        # Not a fast day. orthocal still attaches an allowance note to some
        # feast days; it means nothing on a day with no fast.
        return 'none'
    # A fast day with no allowance noted is an ordinary fast day. Only a day
    # orthocal itself calls "Strict Fast" is shown as strict.
    return allowance or 'fast'


def orthodox_pascha(year):
    """Pascha on the civil (Gregorian) calendar, by the usual Julian reckoning."""
    a, b, c = year % 4, year % 7, year % 19
    d = (19 * c + 15) % 30
    e = (2 * a + 4 * b - d + 34) % 7
    month = (d + e + 114) // 31
    day = (d + e + 114) % 31 + 1
    return dt.date(year, month, day) + dt.timedelta(days=13)


def ordinal(n):
    if 10 <= n % 100 <= 20:
        return '%dth' % n
    return '%d%s' % (n, {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th'))


def week_name(date):
    """'31st Sunday after Pentecost' for a Sunday outside the Triodion and Pentecostarion."""
    if date.weekday() != 6:
        return ''
    pascha = orthodox_pascha(date.year)
    triodion = pascha - dt.timedelta(days=70)
    pentecost = pascha + dt.timedelta(days=49)
    if triodion <= date <= pentecost:
        return ''
    if date < triodion:
        pentecost = orthodox_pascha(date.year - 1) + dt.timedelta(days=49)
    return ordinal((date - pentecost).days // 7) + ' Sunday after Pentecost'


# Titles that only name the day of the week ("Tuesday of the 27th week after
# Pentecost", "31st Sunday after Pentecost"). The calendar shows the week on its
# own line, so these are not repeated as the day's feast.
FILLER = re.compile(r'^(\d+(st|nd|rd|th) Sunday after Pentecost|(Mon|Tues|Wednes|Thurs|Fri|Satur)day of the \d+(st|nd|rd|th) week after Pentecost)$')


def feast_and_rank(day):
    titles = [t for t in (getattr(day, 'titles', None) or []) if t and not FILLER.match(t.strip())]
    feasts = [f for f in (getattr(day, 'feasts', None) or []) if f]
    level = int(getattr(day, 'feast_level', 0) or 0)
    sunday = day.gregorian_date.weekday() == 6
    names = []
    for name in ((titles + feasts) if (sunday or -9 < day.pdist < 7) else (feasts or titles)):
        if not any(name in seen or seen in name for seen in names):
            names.append(name)
    if names:
        name = '; '.join(names)
        if level >= 7 or day.pdist == 0:
            return name, 'great'
        if level >= 3 or sunday:
            return name, 'feast'
        return name, ''
    # No feast named, but a saint of some rank: the first saint, shown as an ordinary line.
    saints = [x for x in (getattr(day, 'saints', None) or []) if x]
    if level >= 3 and saints:
        return saints[0], ''
    return '', ''


def calculated_readings(day):
    out = []
    for reading in day.get_abbreviated_readings():
        ref = reading.pericope.display
        desc = (getattr(reading, 'desc', '') or '').strip()
        out.append(ref + (' (%s)' % desc if desc else ''))
    return out


def oca_readings(year):
    # The job copies oca.org's tables next to this script (parish/oca_raw),
    # because orthocal's Docker image leaves its data folder out.
    for folder in (os.path.join(HERE, 'oca_raw'), os.path.join(ROOT, 'data', 'oca_raw')):
        path = os.path.join(folder, 'readings-%d.json' % year)
        if os.path.exists(path):
            break
    else:
        return {}
    with open(path, encoding='utf-8') as handle:
        raw = json.load(handle)
    out = {}
    for key, groups in raw.items():
        refs = []
        for group in groups:
            label = (group.get('label') or '').strip()
            for citation in group.get('citations') or []:
                refs.append(citation + (' (%s)' % label if label else ''))
        if refs:
            out[key] = refs
    return out


def one_day(date, oca):
    day = Day(date.year, date.month, date.day)
    row = {}
    tone = int(getattr(day, 'tone', 0) or 0)
    if tone:
        row['tone'] = tone
    week = week_name(date)
    if week:
        row['week'] = week
    row['fast'] = fast_word(day)
    feast, rank = feast_and_rank(day)
    if feast:
        row['feast'] = feast
        if rank:
            row['rank'] = rank
    saints = [s for s in (getattr(day, 'saints', None) or []) if s][:3]
    if saints:
        row['saints'] = saints
    readings = oca.get(date.isoformat()) or calculated_readings(day)
    if readings:
        row['readings'] = readings
    return row


def main():
    this_year = dt.date.today().year
    os.makedirs(OUT, exist_ok=True)
    problems = []
    summary = {}
    for year in (this_year - 1, this_year, this_year + 1):
        oca = oca_readings(year)
        days = {}
        date = dt.date(year, 1, 1)
        while date.year == year:
            try:
                days[date.isoformat()] = one_day(date, oca)
            except Exception as error:  # one bad day must not lose the year
                problems.append('%s: %r' % (date.isoformat(), error))
                days[date.isoformat()] = {}
            date += dt.timedelta(days=1)
        with open(os.path.join(OUT, '%d.json' % year), 'w', encoding='utf-8') as handle:
            json.dump(days, handle, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
        summary[str(year)] = {'days': len(days), 'readings_from_oca_org': bool(oca)}
        print('%d: %d days, readings from oca.org table: %s' % (year, len(days), bool(oca)))
    with open(os.path.join(OUT, 'index.json'), 'w', encoding='utf-8') as handle:
        json.dump({'made': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), 'years': summary, 'problems': problems},
                  handle, ensure_ascii=False, indent=1)
    for line in problems[:20]:
        print('PROBLEM ' + line)
    if len(problems) > 10:
        sys.exit('Too many days failed (%d); the year files should not be trusted.' % len(problems))


if __name__ == '__main__':
    main()
