import discord
from discord import app_commands
import requests
import json
import re
import os
import time
from datetime import datetime
from dotenv import load_dotenv
from pathlib import Path
from zoneinfo import ZoneInfo
from datetime import datetime, timezone, timedelta

# -------- CONFIG --------
env_path = Path('.') / '.env'
load_dotenv(dotenv_path=env_path)

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = os.getenv("GUILD_ID")
""" TIMEEDIT_SCHOOL = os.getenv("TIMEEDIT_SCHOOL")         
COURSE_ID = os.getenv("COURSE_ID")               
START_DATE = os.getenv("START_DATE")
END_DATE = os.getenv("END_DATE") """

TIMEEDIT_LOCAL_ICS_FILE = os.getenv("TIMEEDIT_LOCAL_ICS_FILE")

class MyClient(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self):
        await self.tree.sync()

client = MyClient()

# ==========================
# ALLT RELATERAT TILL LOCATION_MAP ÄR UTKOMMENTERAT
# ==========================

TIMEEDIT_LOCATION_MAP = {}
_LOCATION_MAP_FILE = "timeedit_location_map.json"

def _load_location_map():
    try:
        if os.path.exists(_LOCATION_MAP_FILE):
            with open(_LOCATION_MAP_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                TIMEEDIT_LOCATION_MAP.update(data)
                print(f"Loaded {_LOCATION_MAP_FILE} with {len(data)} mappings")
    except Exception as e:
        print(f"Kunde inte ladda location-map: {e}")

def _save_location_map():
    try:
        with open(_LOCATION_MAP_FILE, 'w', encoding='utf-8') as f:
            json.dump(TIMEEDIT_LOCATION_MAP, f, ensure_ascii=False, indent=2)
            print(f"Sparade {_LOCATION_MAP_FILE} med {len(TIMEEDIT_LOCATION_MAP)} mappings")
    except Exception as e:
        print(f"Kunde inte spara location-map: {e}")

# Load persisted mappings at startup
_load_location_map() 
# ==========================


TIMEEDIT_ICS_URL = "https://cloud.timeedit.net/kau/web/schema_kau/ri657QQQY18Zn0Q5658544Z9y6Z05.ics"

# --- skapa intents ---
intents = discord.Intents.default()
intents.guilds = True
intents.messages = True
intents.message_content = True

@client.event
async def on_ready():
    print(f"Botten är online! Namn: {client.user}")

def _parse_ics_dt(dt_str):
    if not dt_str:
        return None
    s = dt_str.strip()
    if ':' in s and not s.startswith('Z') and not s.startswith('202'):
        s = s.split(':', 1)[1]
    try:
        if s.endswith('Z'):
            dt = datetime.strptime(s, '%Y%m%dT%H%M%SZ')
            return dt.isoformat() + 'Z'
        elif 'T' in s:
            dt = datetime.strptime(s, '%Y%m%dT%H%M%S')
            return dt.isoformat()
        else:
            dt = datetime.strptime(s, '%Y%m%d')
            return dt.isoformat()
    except Exception:
        return s

def _clean_ics_text(s):
    if not s:
        return ''
    s = s.replace('\\,', ',').replace('\\;', ';').replace('\\n', '\n')
    return s.strip()

def _is_likely_location(s):
    if not s:
        return False
    s = s.strip()
    s_low = s.lower()
    loc_keywords = ['zoom', 'pl', 'sal', 'minerva', 'room', 'rum', 'lab', 'online', 'byggnad', 'aud', 'hall']
    if any(k in s_low for k in loc_keywords):
        return True
    if re.search(r'\b\d{1,4}\b', s):
        return True
    if re.search(r'[A-ZÅÄÖ]\d', s):
        return True
    if len(s) <= 60 and re.search(r'[\d/\\-]', s):
        return True
    return False

def _choose_location(location_field, description):
    if location_field and location_field.strip():
        return location_field.strip()
    for line in description.splitlines():
        line = line.strip()
        if not line:
            continue
        if _is_likely_location(line):
            return line
    return None

INFO_ROOTS = ['exam', 'examin', 'present', 'presen', 'pres', 'semin', 'individ', 'individual', 'konsult', 'kons', 'superv', 'supervis', 'prakt', 'lab', 'övning', 'presentation']
INFO_MAP = {'prese': 'Presentation', 'pres': 'Presentation', 'present': 'Presentation', 'presentation': 'Presentation', 'exam': 'Examination', 'examin': 'Examination',
    'semin': 'Seminar', 'individ': 'Individual consultation', 'individual': 'Individual consultation', 'superv': 'Supervision', 'supervis': 'Supervision', 'konsult': 'Consultation',
    'prakt': 'Practical', 'lab': 'Lab', 'övning': 'Exercise'
}

def parse_ics_events(ics_text):
    events = []
    name_re = re.compile(r"^[A-ZÅÄÖÉÜÖ][a-zåäöéü'`\-]+(\s+[A-ZÅÄÖÉÜ][a-zåäöéü'`\-]+){0,3}$")

    for part in ics_text.split('BEGIN:VEVENT')[1:]:
        block = part.split('END:VEVENT')[0]

        def get_field(name):
            # Handle ICS folded lines: continuation lines start with space or tab
            lines = block.splitlines()
            for i, line in enumerate(lines):
                if line.startswith(name + ':') or line.startswith(name + ';'):
                    # Everything after the first ':' is the start of the value
                    parts = line.split(':', 1)
                    value = parts[1] if len(parts) > 1 else ''
                    # Append continuation lines (those starting with space or tab)
                    j = i + 1
                    while j < len(lines) and (lines[j].startswith(' ') or lines[j].startswith('\t')):
                        # continuation line without the leading space/tab
                        value += lines[j][1:]
                        j += 1
                    return value.strip()
            return ''

        raw_summary = get_field('SUMMARY') or get_field('TITLE') or ''
        raw_description = get_field('DESCRIPTION') or ''
        raw_location = get_field('LOCATION') or ''
        dtstart = get_field('DTSTART')
        dtend = get_field('DTEND')

        summary = _clean_ics_text(raw_summary)
        description_raw = _clean_ics_text(raw_description)
        location = _clean_ics_text(raw_location)

        # Split description into meaningful lines and classify
        lines = [ln.strip() for ln in re.split(r'[\r\n]+', description_raw) if ln.strip()]
        teachers = []
        info_lines = []
        others = []
        loc_candidates = []

        for line in lines:
            parts = [p.strip() for p in re.split(r'[;,]', line) if p.strip()]
            for part_line in parts:
                if not part_line:
                    continue

                pl_low = part_line.lower()

                # If contains an explicit location hint
                if _is_likely_location(part_line):
                    loc_candidates.append(part_line)
                    continue

                # If looks like info (seminar, exam etc.) - match roots and map to nice names
                matched_info = None
                for root in INFO_ROOTS:
                    if root in pl_low:
                        mapped = INFO_MAP.get(root, None)
                        matched_info = mapped or part_line
                        break
                if matched_info:
                    info_lines.append(matched_info)
                    continue

                # Pure teacher/name detection heuristics (after info detection to avoid misclassifying 'Prese')
                if name_re.match(part_line) and len(part_line.split()) <= 4:
                    teachers.append(part_line)
                    continue

                # If looks like a list of names (e.g., 'Christian Ritter \nMalin Wik') or multiple capitals
                caps = sum(1 for w in part_line.split() if w and w[0].isupper())
                words = len(part_line.split())
                digits = sum(ch.isdigit() for ch in part_line)
                letters = sum(ch.isalpha() for ch in part_line)
                if caps >= max(1, words - 1) and words <= 6 and letters > digits:
                    if ',' not in part_line and '\\n' not in part_line and words > 2:
                        others.append(part_line)
                    else:
                        for p in re.split(r'[,\\/]+', part_line):
                            p = p.strip()
                            if p:
                                teachers.append(p)
                    continue

                others.append(part_line)

        # Choose location: explicit LOCATION field first, then loc_candidates, then scan others for hints
        chosen_location = location if location else (loc_candidates[0] if loc_candidates else None)
        block_low = block.lower()

        # If the block mentions Zoom/Teams/Online, prefer that even if LOCATION is an unhelpful ID
        def _is_uninformative_loc(s):
            if not s:
                return True
            s_low = s.lower()
            # Patterns like 'id 12345' or small numeric ids
            if re.match(r'^\s*(id\b\s*\d+|\d{1,6})\s*$', s_low):
                return True
            # Very short generic strings
            if len(s_low) <= 3 and s_low.isalpha():
                return True
            return False

        if 'zoom' in block_low or 'zoom.us' in block_low or 'teams' in block_low or 'online' in block_low:
            if 'zoom' in block_low or 'zoom.us' in block_low:
                chosen_location = 'Zoom'
            elif 'teams' in block_low:
                chosen_location = 'Microsoft Teams'
            else:
                chosen_location = 'Online'
        else:
            # if the explicit location is present but uninformative (e.g. 'ID 12345'), try to find a better one
            if chosen_location and _is_uninformative_loc(chosen_location):
                found = None
                for o in loc_candidates + others:
                    if _is_likely_location(o):
                        found = o
                        break
                if found:
                    chosen_location = found
                else:
                    # scan description for zoom/online hints
                    if 'zoom' in description_raw.lower():
                        chosen_location = 'Zoom'
                    elif 'teams' in description_raw.lower():
                        chosen_location = 'Microsoft Teams'
            else:
                for o in others:
                    if _is_likely_location(o):
                        chosen_location = o
                        break

        # Map known TimeEdit location IDs (or raw location strings) to friendly labels
        if chosen_location:
            # try numeric id inside the location string (e.g. 'ID 1564693' -> '1564693')
            m = re.search(r"(\d{4,7})", chosen_location)
            if m:
                loc_id = m.group(1)
                mapped = TIMEEDIT_LOCATION_MAP.get(loc_id) or TIMEEDIT_LOCATION_MAP.get(chosen_location.strip())
                if mapped:
                    chosen_location = mapped
            else:
                mapped = TIMEEDIT_LOCATION_MAP.get(chosen_location.strip())
                if mapped:
                    chosen_location = mapped

        # Choose title: prefer info lines (mapped), then first non-teacher non-location other, then summary
        title = ''
        if info_lines:
            title = info_lines[0]
        else:
            for o in others:
                if o and o not in teachers:
                    title = o
                    break
        if not title:
            title = summary or (others[0] if others else 'Event utan namn')

        # Build a clean description: teachers (one per line) + other useful lines
        desc_parts = []
        if teachers:
            seen = set()
            uniq = []
            for t in teachers:
                if t not in seen:
                    seen.add(t)
                    uniq.append(t)
            desc_parts.append('\n'.join(uniq))
        for ls in info_lines + others:
            if ls and ls not in desc_parts:
                desc_parts.append(ls)

        description = '\n\n'.join([p for p in desc_parts if p]).strip()

        start_iso = _parse_ics_dt(dtstart)
        end_iso = _parse_ics_dt(dtend)

        events.append({
            'start': start_iso,
            'end': end_iso,
            'summary': summary,
            'description': description,
            'location': chosen_location or '',
            'text': title,
            'teachers': teachers
        })
    return events

# Slaslashsh-command för att synca events
@client.tree.command(name="createevents", description="Hämtar scheman från TimeEdit")
async def createevents(interaction: discord.Interaction, timeedit_ics_url: str, start_date: str = None):

    response = requests.get(timeedit_ics_url);
    if response.ok and "BEGIN:VCALENDAR" in response.text:
        ics_text = response.text
        # Här har du hela ICS-filen, nu kan du parse:a den
    else:
        print("Misslyckades hämta ICS")

    # Om start_date anges, konvertera till datetime
    if start_date:
        try:
            start_date_dt = datetime.fromisoformat(start_date)
            # Gör aware
            if start_date_dt.tzinfo is None:
                start_date_dt = start_date_dt.replace(tzinfo=ZoneInfo("Europe/Stockholm"))
            # Konvertera till UTC för jämförelse
            start_date_dt = start_date_dt.astimezone(timezone.utc)
        except ValueError:
            await interaction.response.send_message("Felaktigt datumformat, använd YYYY-MM-DD")
            return


    def normalize_time(start_raw, end_raw):
        if not start_raw or not end_raw:
            return None, None
        try:
            # fromisoformat kan inte direkt hantera 'Z', använd datetime.strptime
            if start_raw.endswith('Z'):
                start = datetime.strptime(start_raw, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
            else:
                start = datetime.fromisoformat(start_raw)
                if start.tzinfo is None:
                    start = start.replace(tzinfo=ZoneInfo("Europe/Stockholm"))
                start = start.astimezone(timezone.utc)
            
            if end_raw.endswith('Z'):
                end = datetime.strptime(end_raw, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
            else:
                end = datetime.fromisoformat(end_raw)
                if end.tzinfo is None:
                    end = end.replace(tzinfo=ZoneInfo("Europe/Stockholm"))
                end = end.astimezone(timezone.utc)

            return start, end
        except Exception as e:
            print("Fel vid parse av tider:", e, start_raw, end_raw)
            return None, None

    # TimeEdit API URL
    url = timeedit_ics_url
    
    try:
        response = requests.get(url)
        
        await interaction.response.defer()

        # 1) Try explicit ICS URL if provided
        if timeedit_ics_url:
            r2 = requests.get(timeedit_ics_url)
            print(f"Custom ICS URL: {timeedit_ics_url}, status: {r2.status_code}, Content-Type: {r2.headers.get('Content-Type')}")
            if r2.ok and 'BEGIN:VCALENDAR' in r2.text:
                events = parse_ics_events(r2.text)
            else:
                await interaction.followup.send(f"Misslyckades hämta .ics från timeedit_ics_url (status {r2.status_code}).")

        # 2) Try constructed ri.ics
        if not events:
            ics_url = url.replace('ri.json', 'ri.ics')
            r2 = requests.get(ics_url)
            print(f"Constructed ICS URL: {ics_url}, status: {r2.status_code}, Content-Type: {r2.headers.get('Content-Type')}")
            if r2.ok and 'BEGIN:VCALENDAR' in r2.text:
                events = parse_ics_events(r2.text)
            else:
                await interaction.followup.send(f".ics från TimeEdit kräver autentisering eller returnerar HTML (status {r2.status_code}).")

        # 3) Try local file if provided (accepts either a local path or an http(s) URL)
        if not events and TIMEEDIT_LOCAL_ICS_FILE:
            if TIMEEDIT_LOCAL_ICS_FILE.lower().startswith(('http://', 'https://')):
                r_local = requests.get(TIMEEDIT_LOCAL_ICS_FILE)
                print(f"Local ICS URL: {TIMEEDIT_LOCAL_ICS_FILE}, status: {r_local.status_code}, Content-Type: {r_local.headers.get('Content-Type')}")
                if r_local.ok and 'BEGIN:VCALENDAR' in r_local.text:
                    events = parse_ics_events(r_local.text)
                else:
                    await interaction.followup.send(f"Misslyckades hämta .ics från lokal URL: status {r_local.status_code}. Svar börjar med: {r_local.text[:300]!r}")
            else:
                try:
                    with open(TIMEEDIT_LOCAL_ICS_FILE, 'r', encoding='utf-8') as f:
                        ics_text = f.read()
                    if 'BEGIN:VCALENDAR' in ics_text:
                        events = parse_ics_events(ics_text)
                    else:
                        await interaction.followup.send("Lokal ICS-fil hittades men innehåller inte ett giltigt kalenderformat.")
                except FileNotFoundError:
                    await interaction.followup.send(f"Lokal ICS-fil inte hittad: {TIMEEDIT_LOCAL_ICS_FILE}")

        else:
            # Try JSON first
            try:
                events = response.json()
            except ValueError:
                await interaction.followup.send("JSON från TimeEdit var ogiltig, försöker istället .ics eller lokal fil...")
                # fallback attempts similar to above
                if timeedit_ics_url:
                    r2 = requests.get(timeedit_ics_url)
                    print(f"Custom ICS URL: {timeedit_ics_url}, status: {r2.status_code}, Content-Type: {r2.headers.get('Content-Type')}")
                    if r2.ok and 'BEGIN:VCALENDAR' in r2.text:
                        events = parse_ics_events(r2.text)
                if not events:
                    ics_url = url.replace('ri.json', 'ri.ics')
                    r2 = requests.get(ics_url)
                    print(f"Constructed ICS URL: {ics_url}, status: {r2.status_code}, Content-Type: {r2.headers.get('Content-Type')}")
                    if r2.ok and 'BEGIN:VCALENDAR' in r2.text:
                        events = parse_ics_events(r2.text)
                if not events and TIMEEDIT_LOCAL_ICS_FILE:
                    if TIMEEDIT_LOCAL_ICS_FILE.lower().startswith(('http://', 'https://')):
                        r_local = requests.get(TIMEEDIT_LOCAL_ICS_FILE)
                        print(f"Local ICS URL: {TIMEEDIT_LOCAL_ICS_FILE}, status: {r_local.status_code}, Content-Type: {r_local.headers.get('Content-Type')}")
                        if r_local.ok and 'BEGIN:VCALENDAR' in r_local.text:
                            events = parse_ics_events(r_local.text)
                        else:
                            await interaction.followup.send(f"Misslyckades hämta .ics från lokal URL: status {r_local.status_code}. Svar börjar med: {r_local.text[:300]!r}")
                    else:
                        try:
                            with open(TIMEEDIT_LOCAL_ICS_FILE, 'r', encoding='utf-8') as f:
                                ics_text = f.read()
                            if 'BEGIN:VCALENDAR' in ics_text:
                                events = parse_ics_events(ics_text)
                        except FileNotFoundError:
                            await interaction.followup.send(f"Lokal ICS-fil inte hittad: {TIMEEDIT_LOCAL_ICS_FILE}")

        if not events:
            await interaction.followup.send("Inga events hittades från TimeEdit (kontrollera om schemat är publikt eller använd timeedit_ics_url / TIMEEDIT_LOCAL_ICS_FILE).")
            return

        print(events)
        if not isinstance(events, list):
            await interaction.followup.send(f"TimeEdit returnerar inte en lista med events (fick {type(events)}). Svar börjar med: {str(events)[:500]}")
            return
    except Exception as e:
        await interaction.followup.send(f"Fel vid hämtning från TimeEdit: {e}")
        return

    discord_url = f"https://discord.com/api/v10/guilds/{interaction.guild.id}/scheduled-events"

    headers = {
        "Authorization": f"Bot {DISCORD_TOKEN}",
        "Content-Type": "application/json"
    }

    for e in events:
        start, end = normalize_time(e.get("start"), e.get("end"))

        # Om tider saknas, hoppa
        if start is None or end is None:
            print("Hoppar över pga inga tider:", e)
            continue

        # Slut måste vara efter start
        if end <= start:
            print("Hoppar över pga end <= start:", e)
            continue

        #Måste konventeras till ett format som discord kan hantera för att inte få 400 eller att eventen inte skapas
        start_ts = start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        end_ts = end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        title = (e.get('text') or e.get('summary') or 'Event utan namn').strip()[:100]
        description = (e.get('description') or e.get('summary') or '').strip()[:1000]

        chosen_loc = _choose_location(e.get('location') or '', description)
        location = (chosen_loc or 'Plats ej angiven')[:100]

        payload = {
        "name": (e.get('text') or e.get('summary') or 'Event utan namn').strip()[:100],
        "scheduled_start_time": start.isoformat().replace("+00:00","Z"),
        "scheduled_end_time": end.isoformat().replace("+00:00","Z"),
        "privacy_level": 2,
        "entity_type": 3,
        "description": (e.get('description') or e.get('summary') or '').strip()[:1000],
        "entity_metadata": {"location": _choose_location(e.get('location') or '', e.get('description') or '')[:100]}
        }
        
        while True:
            r = requests.post(discord_url, json=payload, headers=headers)
            if r.status_code == 429:
                retry_after = r.json().get("retry_after", 5)
                print(f"Rate limited! Väntar {retry_after} sekunder...")
                time.sleep(retry_after + 1)
                continue
            elif not r.ok:
                print(f"Fel vid skapande av event: {r.status_code}, {r.text}")
            else:
                print(f"Event '{payload['name']}' skapat!")
            break

        time.sleep(1)  # alltid lite paus för säkerhets skull

client.run(DISCORD_TOKEN)