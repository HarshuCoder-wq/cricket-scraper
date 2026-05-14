"""
scraper/match.py - Scrapes all four tabs of a CREX match detail page.

Tabs scraped:
  • Match Info  → general metadata, toss, officials, weather
  • Squads      → playing XI + bench for both teams
  • Live        → current innings, over-by-over, wagon wheel data
  • Scorecard   → full batting / bowling / fall-of-wickets tables

Each tab is scraped independently so callers can request only what they need.
"""

import logging
import re
from typing import Dict, List, Optional, Any
from bs4 import BeautifulSoup

from .base import BaseScraper
from config import BASE_URL

logger = logging.getLogger(__name__)


class MatchScraper(BaseScraper):
    """
    Scrapes a single match detail page.

    Usage:
        scraper = MatchScraper(detail_url)
        info      = scraper.scrape_info()
        squads    = scraper.scrape_squads()
        live      = scraper.scrape_live()
        scorecard = scraper.scrape_scorecard()
    """

    def __init__(self, detail_url: str):
        super().__init__()
        self.detail_url = detail_url

    # ── Public tab scrapers ───────────────────────────────────────────────

    def scrape_all(self) -> Dict[str, Any]:
        """Scrape all four tabs and return combined dict."""
        html = self._fetch_html(self.detail_url)
        if not html:
            return {}
        soup = BeautifulSoup(html, "lxml")
        return {
            "info":      self._parse_info(soup),
            "squads":    self._parse_squads(soup),
            "live":      self._parse_live(soup),
            "scorecard": self._parse_scorecard(soup),
        }

    def scrape_info(self) -> Dict:
        soup = self._get_soup(self.detail_url)
        return self._parse_info(soup) if soup else {}

    def scrape_squads(self) -> Dict:
        soup = self._get_soup(self.detail_url)
        return self._parse_squads(soup) if soup else {}

    def scrape_live(self) -> Dict:
        """Fetch live tab — may be a separate AJAX endpoint on CREX."""
        live_url = self._live_url()
        soup = self._get_soup(live_url)
        return self._parse_live(soup) if soup else {}

    def scrape_scorecard(self) -> Dict:
        scorecard_url = self._scorecard_url()
        soup = self._get_soup(scorecard_url)
        return self._parse_scorecard(soup) if soup else {}

    # ── URL helpers ───────────────────────────────────────────────────────

    def _live_url(self) -> str:
        # CREX typically appends /live or uses a query param
        base = self.detail_url.rstrip("/")
        return f"{base}/live"

    def _scorecard_url(self) -> str:
        base = self.detail_url.rstrip("/")
        return f"{base}/scorecard"

    # ── Internal fetch ────────────────────────────────────────────────────

    def _get_soup(self, url: str) -> Optional[BeautifulSoup]:
        html = self._fetch_html(url)
        return BeautifulSoup(html, "lxml") if html else None

    def _fetch_html(self, url: str) -> Optional[str]:
        try:
            resp = self.get(url)
            return resp.text
        except Exception as exc:
            logger.error("Failed to fetch %s: %s", url, exc)
            return None

    # ── Tab parsers ───────────────────────────────────────────────────────

    def _parse_info(self, soup: BeautifulSoup) -> Dict:
        """
        Match Info tab: match type, venue, toss, officials, weather.
        """
        info: Dict[str, Any] = {}
        try:
            # Generic key-value rows (e.g. <tr><td>Venue</td><td>...</td></tr>)
            for row in soup.select("table tr, .info-row, [class*='match-info'] li"):
                cells = row.find_all(["td", "span", "div"], limit=2)
                if len(cells) == 2:
                    key = cells[0].get_text(strip=True).lower().replace(" ", "_")
                    val = cells[1].get_text(strip=True)
                    if key and val:
                        info[key] = val

            # Status badge
            status_el = (
                soup.select_one("[class*='status']")
                or soup.select_one("[class*='badge']")
            )
            if status_el:
                info["status"] = status_el.get_text(strip=True).lower()

            # Match title
            h1 = soup.find("h1") or soup.find("h2")
            if h1:
                info["title"] = h1.get_text(strip=True)

        except Exception as exc:
            logger.warning("_parse_info error: %s", exc)
        return info

    def _parse_squads(self, soup: BeautifulSoup) -> Dict:
        """
        Squads tab: playing XI + bench for both teams.
        Returns { "team_a": {...}, "team_b": {...} }
        """
        squads: Dict[str, Any] = {}
        try:
            team_sections = (
                soup.select(".squad-team, [class*='squad']")
                or soup.select("[class*='team']")
            )

            for i, section in enumerate(team_sections[:2]):
                team_key = f"team_{'a' if i == 0 else 'b'}"
                name_el = section.select_one("[class*='team-name'], h3, h4")
                team_name = name_el.get_text(strip=True) if name_el else f"Team {i+1}"

                players = self._extract_players(section)
                squads[team_key] = {
                    "name": team_name,
                    "playing_xi": players[:11],
                    "bench": players[11:],
                }

        except Exception as exc:
            logger.warning("_parse_squads error: %s", exc)
        return squads

    def _parse_live(self, soup: BeautifulSoup) -> Dict:
        """
        Live tab: current score, run rate, current batsmen / bowler,
        recent overs, required run rate.
        """
        live: Dict[str, Any] = {}
        try:
            # Score line e.g. "IND 245/6 (42.3)"
            score_el = (
                soup.select_one("[class*='score']")
                or soup.select_one("[class*='runs']")
            )
            if score_el:
                live["current_score"] = score_el.get_text(strip=True)

            # Current batsmen
            live["batsmen"] = self._extract_current_batsmen(soup)

            # Current bowler
            live["bowler"] = self._extract_current_bowler(soup)

            # Recent overs (last 6 balls)
            live["recent_overs"] = self._extract_recent_overs(soup)

            # Run rates
            for label in ("crr", "rrr", "run_rate", "required_rate"):
                el = soup.select_one(f"[class*='{label}']")
                if el:
                    live[label] = el.get_text(strip=True)

            # Commentary / live feed rows
            commentary = []
            for row in soup.select("[class*='commentary'] li, [class*='ball']")[:20]:
                commentary.append(row.get_text(" ", strip=True))
            live["commentary"] = commentary

        except Exception as exc:
            logger.warning("_parse_live error: %s", exc)
        return live

    def _parse_scorecard(self, soup: BeautifulSoup) -> Dict:
        """
        Scorecard tab: full batting table, bowling table,
        fall of wickets for each innings.
        """
        scorecard: Dict[str, Any] = {"innings": []}
        try:
            innings_blocks = (
                soup.select("[class*='innings']")
                or soup.select("section")
            )

            for block in innings_blocks:
                innings: Dict[str, Any] = {}

                # Innings header
                header = block.select_one("h3, h4, [class*='header']")
                innings["title"] = header.get_text(strip=True) if header else ""

                # Batting table
                innings["batting"] = self._parse_batting_table(block)

                # Bowling table
                innings["bowling"] = self._parse_bowling_table(block)

                # Fall of wickets
                innings["fall_of_wickets"] = self._parse_fow(block)

                # Extras / totals
                innings["extras"] = self._extract_text_by_label(block, "Extras")
                innings["total"]  = self._extract_text_by_label(block, "Total")

                if innings["title"] or innings["batting"]:
                    scorecard["innings"].append(innings)

        except Exception as exc:
            logger.warning("_parse_scorecard error: %s", exc)
        return scorecard

    # ── Fine-grained helpers ──────────────────────────────────────────────

    def _extract_players(self, section) -> List[Dict]:
        players = []
        for el in section.select("[class*='player'], li, tr"):
            name_el = (
                el.select_one("[class*='name']")
                or el.select_one("a")
                or el
            )
            name = name_el.get_text(strip=True)
            if not name or len(name) < 2:
                continue
            role_el = el.select_one("[class*='role'], [class*='type']")
            players.append({
                "name": name,
                "role": role_el.get_text(strip=True) if role_el else "",
                "is_captain": "c)" in name.lower() or "(c)" in name,
                "is_wicketkeeper": "wk)" in name.lower() or "(wk)" in name,
            })
        return players

    def _extract_current_batsmen(self, soup) -> List[Dict]:
        batsmen = []
        for row in soup.select("[class*='batsman'] tr, [class*='striker']")[:2]:
            cells = row.find_all("td")
            if cells:
                batsmen.append({
                    "name":   cells[0].get_text(strip=True) if len(cells) > 0 else "",
                    "runs":   cells[1].get_text(strip=True) if len(cells) > 1 else "",
                    "balls":  cells[2].get_text(strip=True) if len(cells) > 2 else "",
                    "fours":  cells[3].get_text(strip=True) if len(cells) > 3 else "",
                    "sixes":  cells[4].get_text(strip=True) if len(cells) > 4 else "",
                    "sr":     cells[5].get_text(strip=True) if len(cells) > 5 else "",
                })
        return batsmen

    def _extract_current_bowler(self, soup) -> Dict:
        row = soup.select_one("[class*='bowler'] tr, [class*='bowling-now']")
        if not row:
            return {}
        cells = row.find_all("td")
        return {
            "name":    cells[0].get_text(strip=True) if len(cells) > 0 else "",
            "overs":   cells[1].get_text(strip=True) if len(cells) > 1 else "",
            "maidens": cells[2].get_text(strip=True) if len(cells) > 2 else "",
            "runs":    cells[3].get_text(strip=True) if len(cells) > 3 else "",
            "wickets": cells[4].get_text(strip=True) if len(cells) > 4 else "",
        }

    def _extract_recent_overs(self, soup) -> List[str]:
        container = (
            soup.select_one("[class*='recent-over'], [class*='last-over']")
        )
        if not container:
            return []
        return [el.get_text(strip=True) for el in container.find_all(["span", "li"])]

    def _parse_batting_table(self, block) -> List[Dict]:
        rows = []
        table = block.select_one("table[class*='bat'], table")
        if not table:
            return rows
        headers = [th.get_text(strip=True).lower() for th in table.select("thead th")]
        for tr in table.select("tbody tr"):
            cells = [td.get_text(strip=True) for td in tr.find_all("td")]
            if len(cells) >= 3:
                row = dict(zip(headers, cells)) if headers else {}
                if not row:
                    # Fallback column names used by CREX
                    keys = ["batsman", "dismissal", "runs", "balls", "4s", "6s", "sr"]
                    row = dict(zip(keys, cells))
                rows.append(row)
        return rows

    def _parse_bowling_table(self, block) -> List[Dict]:
        rows = []
        tables = block.select("table")
        # Bowling table is usually the second table in an innings block
        table = tables[1] if len(tables) > 1 else None
        if not table:
            return rows
        headers = [th.get_text(strip=True).lower() for th in table.select("thead th")]
        for tr in table.select("tbody tr"):
            cells = [td.get_text(strip=True) for td in tr.find_all("td")]
            if len(cells) >= 3:
                row = dict(zip(headers, cells)) if headers else {}
                if not row:
                    keys = ["bowler", "overs", "maidens", "runs", "wickets", "economy"]
                    row = dict(zip(keys, cells))
                rows.append(row)
        return rows

    def _parse_fow(self, block) -> List[str]:
        fow_el = block.select_one("[class*='wicket'], [class*='fow']")
        if not fow_el:
            return []
        return [span.get_text(strip=True) for span in fow_el.find_all(["span", "li"])]

    @staticmethod
    def _extract_text_by_label(block, label: str) -> str:
        pattern = re.compile(label, re.I)
        el = block.find(string=pattern)
        if el and el.parent:
            sibling = el.parent.find_next_sibling()
            if sibling:
                return sibling.get_text(strip=True)
        return ""
