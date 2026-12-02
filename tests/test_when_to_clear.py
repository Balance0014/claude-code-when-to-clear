"""Synthetic transcripts only. No network, no real usage data."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import when_to_clear as W  # noqa: E402


def reply(i, ctx, write=2_000, out=500, dup=1, ts='2026-10-28T10:00:00Z'):
    """A transcript line for one reply whose context is `ctx` tokens; Claude Code repeats it per content block."""
    e = {'type': 'assistant', 'timestamp': ts,
         'message': {'id': f'msg_{i}', 'usage': {'input_tokens': 3, 'cache_creation_input_tokens': write,
                                                 'cache_read_input_tokens': ctx - write - 3, 'output_tokens': out}}}
    return [json.dumps(e)] * dup


def write(lines):
    d = tempfile.mkdtemp()
    p = os.path.join(d, 's.jsonl')
    with open(p, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    return d, p


class Parse(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual(W.size('200k'), 200_000)
        self.assertEqual(W.size('1.5m'), 1_500_000)
        self.assertEqual(W.size('90000'), 90_000)

    def test_one_reply_counted_once(self):
        _, p = write(reply(1, 80_000, dup=3) + reply(2, 90_000, dup=2) + ['not json', '{"type":"user"}'])
        cs = W.calls(p)
        self.assertEqual(len(cs), 2)
        self.assertEqual(sum(cs[1][1:4]), 90_000)


class Records(unittest.TestCase):
    def test_api_errors_are_not_replies(self):
        err = json.dumps({'type': 'assistant', 'timestamp': '2026-10-28T10:00:00Z', 'message': {
            'id': 'msg_err', 'model': '<synthetic>', 'usage': {'input_tokens': 0, 'output_tokens': 0}}})
        _, p = write([err] + reply(1, 70_000))
        self.assertEqual(len(W.calls(p)), 1)

    def test_first_reply_is_not_a_resend(self):
        r = W.analyze({'a': W.calls(write(reply(1, 70_000, write=69_000) + reply(2, 72_000))[1])}, 200_000)
        self.assertEqual(r['rewrites'], 0)


class Analyze(unittest.TestCase):
    def test_short_sessions_cost_nothing_extra(self):
        r = W.analyze({'a': W.calls(write([l for i in range(20) for l in reply(i, 60_000 + i * 2_000)])[1])}, 200_000)
        self.assertEqual(r['share_over'], 0)
        self.assertEqual(r['saved_share'], 0)
        self.assertEqual(r['clears'], 0)

    def test_long_session_shows_the_tax_and_the_saving(self):
        lines = [l for i in range(200) for l in reply(i, 60_000 + i * 4_000)]   # grows to ~856k
        r = W.analyze({'a': W.calls(write(lines)[1])}, 200_000)
        self.assertGreater(r['share_over'], 0.7)
        self.assertGreater(r['saved_share'], 0.3)
        self.assertLess(r['saved_share'], r['share_over'])
        self.assertGreaterEqual(r['clears'], 4)

    def test_cache_rewrite_is_counted(self):
        lines = reply(1, 300_000, write=2_000) + reply(2, 302_000, write=290_000)   # came back after the cache expired
        r = W.analyze({'a': W.calls(write(lines)[1])}, 200_000)
        self.assertEqual(r['rewrites'], 1)

    def test_real_compaction_resets_the_simulation(self):
        lines = ([l for i in range(60) for l in reply(i, 60_000 + i * 5_000)]
                 + [l for i in range(60, 80) for l in reply(i, 40_000 + (i - 60) * 2_000)])
        r = W.analyze({'a': W.calls(write(lines)[1])}, 200_000)
        self.assertGreaterEqual(r['saved_share'], 0)

    def test_window_filters_old_replies(self):
        d, _ = write(reply(1, 300_000, ts='2020-01-01T00:00:00Z') + reply(2, 310_000, ts='2999-01-01T00:00:00Z'))
        sessions = W.load(d, 7)
        self.assertEqual(sum(len(v) for v in sessions.values()), 1)


class Hook(unittest.TestCase):
    def run_hook(self, lines, sid='s1'):
        _, p = write(lines)
        sys.stdin = io.StringIO(json.dumps({'transcript_path': p, 'session_id': sid}))
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(W.hook(200_000), 0)
        return buf.getvalue()

    def setUp(self):
        W.STATE = os.path.join(tempfile.mkdtemp(), 'nudged.json')

    def test_quiet_below_the_size(self):
        self.assertEqual(self.run_hook(reply(1, 150_000)), '')

    def test_reminds_once_per_step(self):
        out = self.run_hook(reply(1, 210_000))
        self.assertIn('210k tokens', json.loads(out)['systemMessage'])
        self.assertEqual(self.run_hook(reply(1, 250_000)), '')          # same step: stays quiet
        self.assertIn('systemMessage', self.run_hook(reply(1, 320_000)))  # next step: reminds again

    def test_reminds_again_after_compaction(self):
        self.assertIn('systemMessage', self.run_hook(reply(1, 210_000)))
        self.assertIn('systemMessage', self.run_hook(reply(2, 320_000)))
        self.assertEqual(self.run_hook(reply(3, 60_000)), '')            # compacted
        self.assertIn('systemMessage', self.run_hook(reply(4, 220_000)))

    def test_bad_size_never_crashes_the_hook(self):
        _, p = write(reply(1, 300_000))
        sys.stdin = io.StringIO(json.dumps({'transcript_path': p, 'session_id': 'x'}))
        self.assertEqual(W.hook('200kb'), 0)

    def test_never_blocks_or_crashes(self):
        out = self.run_hook(reply(1, 900_000))
        self.assertNotIn('decision', json.loads(out))
        sys.stdin = io.StringIO('garbage')
        self.assertEqual(W.hook(200_000), 0)


NOW = 1_764_000_000


def session(left=252, warm=True, ttl='5m', tokens=348_000, model='claude-opus-5-5', **cache):
    """Status line input, shaped like the docs' example: the cache goes cold `left` seconds from NOW."""
    pc = {'warm': warm, 'caching_observed': True, 'ttl': ttl, 'expires_at': None if left is None else NOW + left,
          'recache_tokens_if_cold': tokens}
    pc.update(cache)
    return {'version': '2.1.334', 'model': {'id': model}, 'prompt_cache': pc}


class StatusLine(unittest.TestCase):
    def line(self, data, **kw):
        return W.statusline(data, now=NOW, **kw)

    def test_warm_shows_when_it_goes_cold_and_what_a_cold_turn_costs(self):
        text, state = self.line(session())
        self.assertEqual(state, 'warm')
        self.assertIn(f'cache warm until {W._clock(NOW + 252)} (4m left of 5m)', text)
        self.assertIn('re-caches 348k tokens: $1.74 instead of $0.07', text)   # Opus 5.5: $5 write, $0.20 read

    def test_one_hour_cache_is_priced_at_the_one_hour_write_rate(self):
        text, _ = self.line(session(left=3_100, ttl='1h', model='claude-sonnet-5-5[1m]'))
        self.assertIn('(51m left of 1h)', text)
        self.assertIn('$1.39 instead of $0.03', text)                          # Sonnet 5.5: $4 write, $0.10 read

    def test_warns_in_the_last_minute(self):
        text, state = self.line(session(left=45))
        self.assertEqual(state, 'soon')
        self.assertIn('cache goes cold in 0:45', text)
        self.assertIn('write the handoff now', text)                           # 348k is past the 200k default
        self.assertNotIn('handoff', self.line(session(left=45, tokens=90_000))[0])
        self.assertEqual(self.line(session(left=100), warn=120)[1], 'soon')

    def test_cold_after_expiry_even_if_the_last_data_said_warm(self):
        text, state = self.line(session(left=-400))
        self.assertEqual(state, 'cold')
        self.assertIn(f'cache cold since {W._clock(NOW - 400)}', text)
        self.assertIn('/clear costs less', text)

    def test_cold_when_the_last_reply_had_no_cache(self):
        text, state = self.line(session(left=None, warm=False, model='claude-fable-5-2'))
        self.assertEqual(state, 'cold')
        self.assertTrue(text.startswith('cache cold · the next turn re-caches 348k tokens: $3.48'))

    def test_unknown_model_gets_tokens_without_dollars(self):
        text, _ = self.line(session(model='some-gateway-model'))
        self.assertIn('re-caches 348k tokens', text)
        self.assertNotIn('$', text)

    def test_no_cost_right_after_compaction(self):
        text, _ = self.line(session(tokens=None))
        self.assertEqual(text, f'cache warm until {W._clock(NOW + 252)} (4m left of 5m)')

    def test_fits_the_terminal(self):
        for width in (200, 76, 46, 10):
            text, _ = self.line(session(left=45), width=width)
            self.assertTrue(len(text) <= width or text == 'cache cold in 0:45', (width, text))
        self.assertEqual(self.line(session(left=45), width=30)[0], 'cache cold in 0:45')

    def test_quiet_before_the_first_reply_and_honest_when_caching_is_off(self):
        self.assertEqual(W.statusline({'version': '2.1.334'}), ('', None))
        self.assertIn('2.1.251', W.statusline({'version': '2.1.200'})[0])
        self.assertIn('none reported', self.line(session(caching_observed=False))[0])

    def test_haiku_long_prompt_rates(self):
        self.assertEqual(W.prices('claude-haiku-5-5', 90_000), (0.125, 0.20, 0.01))
        self.assertEqual(W.prices('claude-haiku-5-5', 150_000), W.HAIKU_LONG)
        self.assertEqual(W.prices('claude-sonnet-4-5-20250929'), (3.75, 6, 0.30))
        self.assertIsNone(W.prices('claude-3-5-sonnet-20241022'))

    def test_command_never_fails(self):
        os.environ['NO_COLOR'] = '1'
        try:
            for stdin in (json.dumps(session(left=-10)), 'garbage', '[]', ''):
                sys.stdin = io.StringIO(stdin)
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(W.status_main('200k', '60'), 0)
                self.assertNotIn('\033', buf.getvalue())
        finally:
            del os.environ['NO_COLOR']


if __name__ == '__main__':
    unittest.main()
