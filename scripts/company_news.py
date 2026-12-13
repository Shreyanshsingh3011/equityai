"""Read the pinned sentiment and headline archives. Retain no article text in output."""
import csv
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

import numpy as np

REVISION = '7a03a7bd3cfe89da7788692a68045dd41a0a3236'
SENTIMENT = 'b7f8dea229f519a127ff330be6ab35da80c2e59bfcd47a04bf579244d9bd17a5'
ARTICLES = '459ce8da581d73cacc07e320ee4038175317cea114cf4ad0331645d01bcd7ddd'
ALIASES = {
    'ADANIENT': 'Adani Enterprises', 'ADANIPORTS': 'Adani Ports', 'APOLLOHOSP': 'Apollo Hospitals',
    'ASIANPAINT': 'Asian Paints', 'AXISBANK': 'Axis Bank', 'BAJAJ-AUTO': 'Bajaj Auto',
    'BAJAJFINSV': 'Bajaj Finserv', 'BAJFINANCE': 'Bajaj Finance', 'BEL': 'Bharat Electronics',
    'BHARTIARTL': 'Bharti Airtel|Airtel', 'CIPLA': 'Cipla', 'COALINDIA': 'Coal India',
    'DRREDDY': "Dr Reddy|Dr. Reddy", 'EICHERMOT': 'Eicher Motors', 'ETERNAL': 'Eternal',
    'GRASIM': 'Grasim', 'HCLTECH': 'HCLTech|HCL Technologies|HCL Tech', 'HDFCBANK': 'HDFC Bank',
    'HDFCLIFE': 'HDFC Life', 'HINDALCO': 'Hindalco', 'HINDUNILVR': 'Hindustan Unilever|HUL',
    'ICICIBANK': 'ICICI Bank', 'INDIGO': 'IndiGo|InterGlobe Aviation', 'INFY': 'Infosys', 'ITC': 'ITC',
    'JIOFIN': 'Jio Financial', 'JSWSTEEL': 'JSW Steel', 'KOTAKBANK': 'Kotak Mahindra Bank|Kotak Bank',
    'LT': 'Larsen & Toubro|L&T', 'M&M': 'Mahindra & Mahindra|M&M', 'MARUTI': 'Maruti Suzuki|Maruti',
    'MAXHEALTH': 'Max Healthcare', 'NESTLEIND': 'Nestle India|Nestlé India', 'NTPC': 'NTPC',
    'ONGC': 'ONGC', 'POWERGRID': 'Power Grid Corporation|Power Grid Corp|PowerGrid',
    'RELIANCE': 'Reliance Industries|RIL', 'SBILIFE': 'SBI Life', 'SBIN': 'State Bank of India|SBI',
    'SHRIRAMFIN': 'Shriram Finance', 'SUNPHARMA': 'Sun Pharma|Sun Pharmaceutical',
    'TATACONSUM': 'Tata Consumer', 'TATASTEEL': 'Tata Steel', 'TCS': 'TCS|Tata Consultancy Services',
    'TECHM': 'Tech Mahindra', 'TITAN': 'Titan', 'TMPV': 'Tata Motors Passenger Vehicles',
    'TRENT': 'Trent', 'ULTRACEMCO': 'UltraTech Cement', 'WIPRO': 'Wipro',
}
LOOKUP = {a.lower(): k for k, variants in ALIASES.items() for a in variants.split('|')}
ISSUER = re.compile(r'\b(?:' + '|'.join(map(re.escape, sorted(LOOKUP, key=len, reverse=True))) + r')\b')
QUARTER = re.compile(r'\b(?:q[1-4]|quarter(?:ly)?|[1-4]q)\b')
OUTLOOK = re.compile(r'\b(?:preview|previews|expect(?:s|ed)?|may|likely|could|estimates?|seen|'
                     r'forecast\w*|projects?|ahead|watch|will|to report|to post|live updates)\b|\?')
MOVE = re.compile(r'\b(?:net )?(?:profit|pat)\s+(?:is |at |yoy |after tax )*'
                  r'(up|rises?|rose|jumps?|grew|grows?|gains?|surges?|doubles?|climbs?|soars?|'
                  r'down|drops?|falls?|fell|declines?|dips?|slips?|plunges?|tumbles?)\b')
NEGATIVE = re.compile('down|drop|fall|fell|decline|dip|slip|plunge|tumble')


def reported_move(title):
    title = ' '.join(title.lower().split())
    if not QUARTER.search(title) or OUTLOOK.search(title):
        return None
    moves = MOVE.findall(title)
    if len(moves) != 1:
        return None
    names = {LOOKUP[a] for a in ISSUER.findall(title)}
    if len(names) != 1 or re.search(r'\bsbi (?:life|cards?)\b', title) and 'SBIN' in names:
        return None
    return names.pop(), -1 if NEGATIVE.match(moves[0]) else 1


def read_headlines(path):
    votes = defaultdict(Counter)
    seen = set()
    with path.open(encoding='utf-8', newline='') as f:
        for row in csv.DictReader(f):
            event = reported_move(row['title'])
            if event is None:
                continue
            identity = (row['date'], ' '.join(row['title'].lower().split()))
            if identity in seen:
                continue
            seen.add(identity)
            symbol, sign = event
            votes[date.fromisoformat(row['date']), symbol][sign] += 1
    # Count each day once, ignoring conflicting directions on the same day.
    return {k: next(iter(v)) for k, v in votes.items() if len(v) == 1}


def read_days(path, events):
    data = defaultdict(dict)
    with path.open(encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f):
            day, symbol = date.fromisoformat(r['Date']), r['Symbol']
            if symbol in data[day]:
                raise ValueError('Duplicate news entry')
            direct, sector = [float(r[k + '_news_pos']) - float(r[k + '_news_neg'])
                              for k in ('direct', 'sectoral')]
            count = int(r['direct_news_count'])
            if count < 0 or not (-1 <= direct <= 1 and -1 <= sector <= 1):
                raise ValueError('Bad news feature')
            data[day][symbol] = (count, count * direct, count * (direct - sector), events.get((day, symbol), 0))
    if any(rows.keys() != ALIASES.keys() for rows in data.values()):
        raise ValueError('Incomplete issuer panel')
    return data


def news_block(data, day):
    # Leave a complete intervening calendar day. No padding before or after the archive.
    days = [day - timedelta(days=i) for i in range(2, 30)]
    if not all(d in data for d in days):
        return {}
    block = np.array([[data[d][s] for s in ALIASES] for d in days])
    x = []
    for window in (block[:7], block[7:]):
        n, signed, relative, event = window.sum(axis=0).T
        x.extend([np.log1p(n), signed / (n + 1), relative / (n + 1),
                  np.clip(event, -1, 1), (window[:, :, 3] != 0).any(axis=0)])
    return dict(zip(ALIASES, np.array(x).T))
