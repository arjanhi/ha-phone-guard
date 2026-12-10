"""Regression tests: malformed data, fail-closed routing, AGI and HA reporting."""
from copy import deepcopy
from dataclasses import asdict
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'phone_guard/rootfs/opt/phone_guard'
sys.path.insert(0, str(SRC))
from guard import AuditLogger, GuardPolicy, HomeAssistantReporter, normalize_number
from render_config import ConfigError, build_extensions, build_pjsip, build_rtp, render, runtime_policy, validate_options

OPTIONS = json.loads((ROOT / 'tests/sample_options.json').read_text(encoding='utf-8'))
AGI_PATH = ROOT / 'phone_guard/rootfs/var/lib/asterisk/agi-bin/phone_guard.py'
spec = importlib.util.spec_from_file_location('phone_guard_agi', AGI_PATH)
agi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agi)


def policy_data():
    data = runtime_policy(validate_options(deepcopy(OPTIONS)))
    data.update(home_assistant_events=False, home_assistant_sensors=False)
    return data


class NumberSecurityTests(unittest.TestCase):
    def test_bad_e164_numbers(self):
        for number in ('+0', '+031612345678', '00031612345678', '+' + '1'*16,
                       '0' + '1'*15, '1'*16, '++31612345678', '31+612345678', '00'):
            with self.subTest(number=number):
                self.assertEqual(normalize_number(number), '')

    def test_non_numeric_payloads(self):
        for number in ('0612345678,123', '0612345678@provider', '0612345678#',
                       '0612345678*', '0612345678;comment', '${EXTEN}', '０６１２３４５６７８'):
            with self.subTest(number=number):
                self.assertEqual(normalize_number(number), '')

    def test_international_number(self):
        self.assertEqual(normalize_number('0033123456789'), '+33123456789')
        self.assertEqual(normalize_number('0201234567'), '+31201234567')
        self.assertEqual(normalize_number('0123456789', '33'), '+33123456789')

    def test_normalization_is_idempotent(self):
        for number in ('112', '06 12345678', '+33123456789', '0031612345678', '0201234567'):
            with self.subTest(number=number):
                normalized = normalize_number(number)
                self.assertEqual(normalize_number(normalized), normalized)


class PolicySecurityTests(unittest.TestCase):
    def setUp(self):
        self.data = policy_data()
        self.policy = GuardPolicy(self.data)

    def test_lists_are_independent(self):
        self.assertFalse(self.policy.check('in', '0209876543').allowed)
        self.assertFalse(self.policy.check('in', '112').allowed)
        self.data['outgoing'] = {}
        self.assertFalse(GuardPolicy(self.data).check('out', '0612345678').allowed)

    def test_no_prefix_match(self):
        for number in ('061234567', '06123456780', '0612345679'):
            for direction in ('in', 'out'):
                with self.subTest(number=number, direction=direction):
                    self.assertFalse(self.policy.check(direction, number).allowed)

    def test_blocked_destination_is_empty(self):
        result = self.policy.check('out', '0611111111')
        self.assertFalse(result.allowed)
        self.assertEqual(result.dial_number, '')

    def test_incoming_does_not_create_dial_number(self):
        self.assertEqual(self.policy.check('in', '0612345678').dial_number, '')

    def test_invalid_direction(self):
        result = self.policy.check('other', '0612345678')
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, 'invalid_direction')

    def test_anonymous(self):
        for number in (None, '', 'anonymous', 'unknown', 'restricted', 'private'):
            with self.subTest(number=number):
                self.assertFalse(self.policy.check('in', number).allowed)

    def test_empty_lists_block_all(self):
        self.data.update(incoming={}, outgoing={}, emergency={})
        p = GuardPolicy(self.data)
        for direction in ('in', 'out'):
            for number in ('112', '0612345678'):
                self.assertFalse(p.check(direction, number).allowed)

    def test_runtime_corruption_rejected(self):
        for field, value in (('incoming', []), ('outgoing', {'0612345678':'Jan'}),
                             ('emergency', {'112': None}), ('outbound_format','bad'),
                             ('country_code','0'), ('log_calls','false')):
            with self.subTest(field=field):
                data = deepcopy(self.data)
                data[field] = value
                with self.assertRaises(ValueError):
                    GuardPolicy(data)

    def test_policy_requires_all_maps(self):
        del self.data['outgoing']
        with self.assertRaises(ValueError):
            GuardPolicy(self.data)


class ConfigurationSecurityTests(unittest.TestCase):
    def check_invalid(self, field, value):
        options = deepcopy(OPTIONS)
        options[field] = value
        with self.assertRaises(ConfigError):
            validate_options(options)

    def test_invalid_boolean_values(self):
        for field in ('provider_registration', 'provider_auth_enabled', 'log_calls',
                      'home_assistant_events', 'home_assistant_sensors'):
            for value in ('false', 0, None):
                with self.subTest(field=field, value=value):
                    self.check_invalid(field, value)

    def test_invalid_ports_and_timeout(self):
        for field, value in (('sip_listen_port', 0), ('provider_port', 65536),
                             ('provider_port', 5060.5), ('provider_port', True),
                             ('call_timeout_seconds', 601), ('call_timeout_seconds', 5.5),
                             ('rtp_port_start', 10001), ('rtp_port_end', 9999),
                             ('rtp_port_start', 100), ('sip_listen_port', 10005)):
            with self.subTest(field=field, value=value):
                self.check_invalid(field, value)

    def test_config_injection_rejected(self):
        for field in ('phone_password', 'provider_password', 'provider_host', 'provider_username'):
            for value in ('secret\ncontext=default', 'secret;comment', 'secret\x00malformed'):
                with self.subTest(field=field, value=value):
                    self.check_invalid(field, value)

    def test_invalid_number_entries(self):
        for value in (None, {}, [None], [{'number':'anonymous'}], [{'number':'*'}],
                      [{'number':'06*'}], [{'number':'+000'}]):
            with self.subTest(value=value):
                self.check_invalid('outgoing_numbers', value)

    def test_missing_provider_credentials(self):
        self.check_invalid('provider_username', '')
        self.check_invalid('provider_password', '')

    def test_bad_country_codes(self):
        for value in ('0','031','1234','+31','abc'):
            with self.subTest(value=value):
                self.check_invalid('country_code', value)

    def test_ip_trunk_without_auth(self):
        options = deepcopy(OPTIONS)
        options.update(provider_registration=False, provider_auth_enabled=False,
                       provider_username='', provider_password='')
        pjsip = build_pjsip(validate_options(options))
        self.assertNotIn('type=registration', pjsip)
        self.assertNotIn('outbound_auth=provider', pjsip)
        self.assertIn('auth=1001', pjsip)

    def test_provider_identity_is_ip_only_and_defaults_to_host(self):
        options = deepcopy(OPTIONS)
        options['provider_match'] = []
        pjsip = build_pjsip(validate_options(options))
        self.assertIn('context=from-provider\nidentify_by=ip', pjsip)
        self.assertIn('context=from-phone\nidentify_by=username', pjsip)
        self.assertIn('type=identify\nendpoint=provider\nmatch=sip.example.net', pjsip)
        self.assertNotIn('line=yes', pjsip)

    def test_dialplan_has_explicit_fail_closed_branches(self):
        plan = build_extensions(validate_options(OPTIONS))
        for section in plan.split('[from-')[1:]:
            self.assertLess(section.index('Set(PG_ALLOWED=0)'), section.index('AGI('))
            self.assertLess(section.index('AGISTATUS'), section.index(',Dial('))
            self.assertIn('Hangup(21)', section)
            self.assertNotIn('include =>', section)
        self.assertIn('CALLERID(num-pres)', plan)
        self.assertIn('Set(PG_DIAL_NUMBER=)', plan)
        self.assertNotIn('check,out,${EXTEN}', plan)

    def test_hangup_does_not_repeat_policy_check(self):
        plan = build_extensions(validate_options(OPTIONS))
        for section in plan.split('[from-')[1:]:
            self.assertIn('exten => h,1,NoOp(Phone Guard call ended)', section)

    def test_bad_provider_matches(self):
        for value in (['0.0.0.0/0'], ['::/0'], ['0.0.0.0'], ['203.0.113.1/99'], ['*']):
            with self.subTest(value=value):
                self.check_invalid('provider_match', value)

    def test_rtp_configuration(self):
        self.assertIn('rtpstart=10000\nrtpend=10020', build_rtp(validate_options(OPTIONS)))


class RenderFileTests(unittest.TestCase):
    def test_render_writes_private_config_and_policy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            options = root / 'options.json'
            options.write_text(json.dumps(OPTIONS))
            render(options, asterisk_dir=root/'asterisk', runtime_dir=root/'data')
            for name in ('pjsip.conf', 'extensions.conf', 'rtp.conf'):
                path = root/'asterisk'/name
                self.assertTrue(path.is_file())
                if sys.platform != 'win32':
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            policy = root/'data/runtime.json'
            self.assertTrue(GuardPolicy.from_file(policy).check('out', '0612345678').allowed)
            self.assertNotIn('provider-secret', policy.read_text())
            if sys.platform != 'win32':
                self.assertEqual(policy.stat().st_mode & 0o777, 0o640)

    def test_invalid_config_does_not_overwrite_previous_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            options = root/'options.json'
            options.write_text(json.dumps(OPTIONS))
            render(options, asterisk_dir=root/'asterisk', runtime_dir=root/'data')
            old = (root/'asterisk/pjsip.conf').read_bytes()
            bad = deepcopy(OPTIONS)
            bad['phone_password'] = 'bad'
            options.write_text(json.dumps(bad))
            with self.assertRaises(ConfigError):
                render(options, asterisk_dir=root/'asterisk', runtime_dir=root/'data')
            self.assertEqual((root/'asterisk/pjsip.conf').read_bytes(), old)


class AGITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.runtime = Path(self.temp.name) / 'runtime.json'
        self.audit = Path(self.temp.name) / 'calls.jsonl'
        self.runtime.write_text(json.dumps(policy_data()), encoding='utf-8')

    def run_agi(self, direction='out', number='0612345678', presentation='allowed',
                action='check', responses=None):
        env = f'agi_extension: {number}\nagi_callerid: {number}\n\n'
        stdin = io.StringIO(env + ('200 result=1\n'*10 if responses is None else responses))
        stdout = io.StringIO()
        with patch.object(agi, 'RUNTIME_PATH', self.runtime), patch.object(agi, 'LOG_PATH', self.audit), \
             patch.object(sys, 'argv', [str(AGI_PATH), action, direction, presentation]), \
             patch.object(sys, 'stdin', stdin), patch.object(sys, 'stdout', stdout), \
             patch.object(sys, 'stderr', io.StringIO()):
            result = agi.main()
        self.assertEqual(result, 0)
        return stdout.getvalue()

    def test_allow_sets_permission_last(self):
        commands = self.run_agi()
        self.assertIn('SET VARIABLE PG_DIAL_NUMBER "+31612345678"', commands)
        self.assertTrue(commands.strip().endswith('SET VARIABLE PG_ALLOWED "1"'))
        self.assertTrue(json.loads(self.audit.read_text())['allowed'])

    def test_denial_sets_empty_destination(self):
        commands = self.run_agi(number='0611111111')
        self.assertIn('SET VARIABLE PG_ALLOWED "0"', commands)
        self.assertIn('SET VARIABLE PG_DIAL_NUMBER ""', commands)
        self.assertNotIn('PG_ALLOWED "1"', commands)

    def test_incoming_allowed(self):
        self.assertIn('PG_ALLOWED "1"', self.run_agi(direction='in'))

    def test_private_number_not_allowed_even_if_on_list(self):
        for presentation in ('prohib', 'prohib_not_screened', 'unavailable', ''):
            with self.subTest(presentation=presentation):
                self.assertIn('PG_ALLOWED "0"', self.run_agi(direction='in', presentation=presentation))

    def test_comma_in_number_is_not_truncated(self):
        self.assertIn('PG_ALLOWED "0"', self.run_agi(number='0612345678,999'))

    def test_missing_policy_fails_closed(self):
        self.runtime.unlink()
        commands = self.run_agi()
        self.assertIn('PG_ALLOWED "0"', commands)
        self.assertIn('PG_REASON "policy_error"', commands)

    def test_corrupt_policy_fails_closed(self):
        self.runtime.write_text('{bad json', encoding='utf-8')
        self.assertIn('PG_ALLOWED "0"', self.run_agi())

    def test_wrong_policy_shape_fails_closed(self):
        self.runtime.write_text('[]', encoding='utf-8')
        self.assertIn('PG_ALLOWED "0"', self.run_agi())

    def test_invalid_action_fails_closed(self):
        self.assertIn('PG_ALLOWED "0"', self.run_agi(action='unknown'))

    def test_agi_error_stops_before_allow(self):
        stdout = io.StringIO()
        stdin = io.StringIO('agi_extension: 0612345678\n\n510 Invalid or unknown command\n')
        with patch.object(agi, 'RUNTIME_PATH', self.runtime), patch.object(sys, 'argv', [str(AGI_PATH),'check','out']), \
             patch.object(sys, 'stdin', stdin), patch.object(sys, 'stdout', stdout):
            with self.assertRaises(RuntimeError):
                agi.main()
        self.assertNotIn('PG_ALLOWED "1"', stdout.getvalue())

    def test_audit_error_does_not_change_decision(self):
        with patch.object(agi.AuditLogger, 'write', side_effect=OSError('disk full')):
            self.assertIn('PG_ALLOWED "1"', self.run_agi())

    def test_reporter_error_does_not_change_decision(self):
        data = policy_data()
        data['home_assistant_events'] = True
        self.runtime.write_text(json.dumps(data), encoding='utf-8')
        with patch.object(agi.HomeAssistantReporter, 'report', side_effect=RuntimeError('offline')):
            self.assertIn('PG_ALLOWED "1"', self.run_agi())


class ReportingTests(unittest.TestCase):
    def setUp(self):
        policy = GuardPolicy(policy_data())
        self.allowed = policy.check('in', '0612345678')
        self.blocked = policy.check('out', '0611111111')

    def test_audit_appends_json_lines(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'calls.jsonl'
            logger = AuditLogger(path)
            logger.write(self.allowed)
            logger.write(self.blocked)
            self.assertEqual([json.loads(line) for line in path.read_text().splitlines()],
                             [asdict(self.allowed), asdict(self.blocked)])

    def test_reports_event_and_blocked_sensors(self):
        reporter = HomeAssistantReporter(token='fake')
        with patch.object(reporter, '_post') as post:
            reporter.report(self.blocked, True, True)
        paths = [call.args[0] for call in post.call_args_list]
        self.assertEqual(paths, ['/events/phone_guard_call', '/states/sensor.phone_guard_last_outgoing_call',
                                 '/states/sensor.phone_guard_last_blocked_call'])

    def test_no_http_when_disabled_or_no_token(self):
        with patch('guard.request.urlopen') as urlopen:
            HomeAssistantReporter(token='fake').report(self.allowed, False, False)
            HomeAssistantReporter(token='').report(self.allowed, True, True)
            urlopen.assert_not_called()

    def test_network_failure_is_nonfatal(self):
        with patch('guard.request.urlopen', side_effect=URLError('offline')) as urlopen, \
             patch.object(sys, 'stderr', io.StringIO()):
            HomeAssistantReporter(token='fake').report(self.blocked, True, True)
        self.assertEqual(urlopen.call_count, 3)

    def test_http_request_has_expected_token_and_payload(self):
        with patch('guard.request.urlopen') as urlopen:
            HomeAssistantReporter(token='fake').report(self.allowed, True, False)
        req = urlopen.call_args.args[0]
        self.assertEqual(req.full_url, 'http://supervisor/core/api/events/phone_guard_call')
        self.assertEqual(req.get_header('Authorization'), 'Bearer fake')
        self.assertTrue(json.loads(req.data)['allowed'])


if __name__ == '__main__':
    unittest.main()
