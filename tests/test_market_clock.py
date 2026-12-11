"""The browser schedule must preserve the existing server calendar's behavior."""
import ast
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import unittest


APP = Path(__file__).resolve().parents[1]


class MarketClockTests(unittest.TestCase):
    def test_browser_matches_server_at_sessions_holidays_and_dst_boundaries(self):
        path = APP / 'server_code/market_status.py'
        tree = ast.parse(path.read_text())
        tree.body = [node for node in tree.body if not (isinstance(node, ast.Import)
                     and any(name.name.startswith('anvil') for name in node.names))]
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == 'get_us_market_status':
                node.decorator_list = []
        namespace = {}
        exec(compile(tree, str(path), 'exec'), namespace)
        days = set()
        for year in (2021, 2022, 2025, 2026, 2027):
            days.update(namespace['_holidays_for_year'](year))
            for month in (3, 7, 11, 12):
                for day in (1, 3, 8, 9, 15, 24, 27, 31):
                    try:
                        days.add(datetime(year, month, day).date())
                    except ValueError:
                        pass
        days.update(namespace['_SPECIAL_CLOSURES'])
        dates = sorted({day + timedelta(days=offset) for day in days for offset in (-1, 0, 1)})
        moments = [datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)
                   for day in dates for hour, minute in
                   ((0, 0), (8, 0), (9, 0), (13, 29), (13, 30), (14, 29), (14, 30),
                    (17, 0), (18, 0), (20, 0), (21, 0), (22, 0))]
        script = """
          import fs from 'node:fs';
          const source = fs.readFileSync('theme/assets/market_status.js', 'utf8');
          const {statusAt} = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));
          const timestamps = JSON.parse(fs.readFileSync(0, 'utf8'));
          console.log(JSON.stringify(timestamps.map(timestamp => statusAt(timestamp))));
        """
        result = subprocess.run(['node', '--input-type=module', '-e', script], cwd=APP,
            input=json.dumps([int(moment.timestamp()*1000) for moment in moments]),
            text=True, capture_output=True, check=True)
        actual = json.loads(result.stdout)
        timestamp_fields = ('checked_at', 'next_change', 'next_regular_open', 'session_end')
        for moment, browser in zip(moments, actual):
            expected = namespace['_status_at'](moment)
            for field in timestamp_fields:
                for value in (expected, browser):
                    if value[field] is not None:
                        value[field] = datetime.fromisoformat(value[field].replace('Z', '+00:00'))
            self.assertEqual(browser.pop('scope'), expected.pop('scope') + ' Uses your device clock.')
            self.assertEqual(browser, expected, moment.isoformat())
        self.assertEqual(len(actual), len(moments))


if __name__ == '__main__':
    unittest.main()
