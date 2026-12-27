"""Regression tests for the v2 token fingerprint, conditions and approvals."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'scripts'))
from brandlib import TokenError, TokenResolver, flatten_tokens, read_token_json, token_fingerprint
from check_bundle import check
from export_public import export, filter_tokens


class ResolverTests(unittest.TestCase):
    def test_hex_only_normalization(self):
        def fp(typ, value):
            return token_fingerprint({'x-brand-token':'x'}, {'x':{'$type':typ,'$value':value}})
        self.assertEqual(fp('color','#AABBCC'),fp('color','#aabbcc'))
        self.assertNotEqual(fp('fontFamily','ABC'),fp('fontFamily','abc'))
        self.assertNotEqual(fp('color','#aabbcc'),fp('fontFamily','#aabbcc'))

    def test_root_alias_type_mismatch(self):
        with self.assertRaisesRegex(TokenError,'conflicts'):
            TokenResolver({'a':{'$type':'color','$value':'{b}'},'b':{'$type':'fontFamily','$value':'Font'}}).resolve('a')

    def test_nested_resolution_and_inlining(self):
        dimension={'value':4,'unit':'px'}
        tokens={'p':{'$type':'dimension','$value':dimension},'s':{'$type':'shadow','$value':{'offsetX':'{p}'}}}
        meta={'x-brand-token':'s'}
        before=token_fingerprint(meta,tokens)
        tokens['s']['$value']['offsetX']=dimension
        self.assertEqual(before,token_fingerprint(meta,tokens))
        tokens['s']['$value']['offsetX']='{p}'
        tokens['p']['$value']={'value':12,'unit':'px'}
        self.assertNotEqual(before,token_fingerprint(meta,tokens))

    def test_nested_cycle_missing_and_wrong_type(self):
        for value in ('{s}','{missing}','{font}'):
            with self.subTest(value=value), self.assertRaises(TokenError):
                TokenResolver({'s':{'$type':'shadow','$value':{'offsetX':value}},'font':{'$type':'fontFamily','$value':'Font'}}).resolve('s')

    def test_inherited_type(self):
        tokens=flatten_tokens({'group':{'$type':'color','item':{'$value':'#ABCDEF'}}})
        self.assertEqual(TokenResolver(tokens).resolve('group.item'),{'type':'color','value':'#abcdef'})

    def test_dotted_key_is_rejected(self):
        with self.assertRaises(TokenError): flatten_tokens({'a.b':{'$type':'number','$value':1}})

    def test_duplicate_keys_and_nonfinite(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'tokens.json'
            for raw in ('{"x":1,"x":2}','{"x":NaN}'):
                p.write_text(raw)
                with self.assertRaises(TokenError): read_token_json(p)
        for value in (None,float('inf')):
            with self.assertRaises(TokenError): TokenResolver({'x':{'$type':'number','$value':value}}).resolve('x')


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'current'
        shutil.copytree(REPO/'example',self.root)
        self.rule=self.root/'glossary/color/brass.md'
        # A frozen copy of Brass from before its 2026-12-27 narrowing: legacy token
        # fingerprint, no conditions. These tests change it; the example stays as it is.
        shutil.copy(REPO/'tests/fixtures/brass_legacy.md',self.rule)

    def test_earlier_fingerprint_is_accepted_with_a_note(self):
        errors,warnings=check(self.root)
        self.assertFalse(errors); self.assertTrue(any('legacy token fingerprint' in w for w in warnings))
        self.assertFalse(any('token value' in w and 'changed' in w for w in warnings))

    def test_invalid_approval_does_not_write(self):
        p=self.root/'tokens.json'; data=json.loads(p.read_text()); data['color']['brand-accent']['$value']='{color.brand-accent}';p.write_text(json.dumps(data))
        before=self.rule.read_bytes()
        result=subprocess.run([sys.executable,str(REPO/'scripts/approve.py'),str(self.rule),'--by','human:synthetic-test-fixture'],capture_output=True)
        self.assertNotEqual(result.returncode,0); self.assertEqual(before,self.rule.read_bytes())

    # -- conditions and combined behaviour --

    BECAUSE='x-brand-token-because: [{ contrast: [color.brand-accent, color.surface], below: 4.5 }]'
    REQUIRES='x-brand-token-requires: [{ contrast: [color.text, color.surface], at-least: 4.5 }]'

    def approve(self,*extra):
        return subprocess.run([sys.executable,str(REPO/'scripts/approve.py'),str(self.rule),'--by',
            'human:synthetic-test-fixture','--at','2026-12-24T09:00:00Z',*extra],capture_output=True,text=True)

    def add(self,line):
        self.rule.write_text(self.rule.read_text().replace('x-brand-rule-type:',line+'\nx-brand-rule-type:',1))
        return self.approve()

    def token(self,path,value):
        p=self.root/'tokens.json'; data=json.loads(p.read_text()); node=data
        for part in path.split('.'): node=node[part]
        node['$value']=value; p.write_text(json.dumps(data))

    def test_broken_reason_warns_and_holding_reason_keeps_the_reread(self):
        self.assertEqual(self.add(self.BECAUSE).returncode,0)
        for value,broken in (('#ad8a54',False),('#7ed8a5',False),('#7a5c2e',True)):
            with self.subTest(value=value):
                self.token('primitive.color.brass-500',value); errors,warnings=check(self.root)
                self.assertEqual(errors,[])
                self.assertEqual(broken,any('stated reason does not hold' in w for w in warnings))
                self.assertTrue(any('brass.md' in w and 'token value' in w for w in warnings))

    def test_broken_requirement_fails_without_a_depends_entry(self):
        self.assertEqual(self.add(self.REQUIRES).returncode,0)
        self.token('primitive.color.cast-iron-900','#eeeeee')
        self.assertTrue(any('requirement does not hold' in e for e in check(self.root)[0]))

    def test_condition_that_does_not_hold_cannot_be_approved(self):
        self.assertEqual(self.add(self.REQUIRES.replace('color.text','color.brand-accent')).returncode,2)

    def run_check(self,*extra):
        return subprocess.run([sys.executable,str(REPO/'scripts/check_bundle.py'),str(self.root),*extra],
            capture_output=True,text=True)

    def test_broken_reason_warns_fails_strict_and_blocks_reapproval(self):
        # A reason that stops holding leaves the rule usable, flagged for a re-read.
        # Approving it again needs the corrected reason first.
        self.assertEqual(self.add(self.BECAUSE).returncode,0)
        self.token('primitive.color.brass-500','#7a5c2e')
        normal,strict=self.run_check(),self.run_check('--strict')
        self.assertEqual(normal.returncode,0)
        self.assertIn('WARNING glossary/color/brass.md: stated reason does not hold',strict.stdout)
        self.assertEqual(strict.returncode,1)
        before=self.rule.read_bytes()
        self.assertEqual(self.approve().returncode,2)
        self.assertEqual(before,self.rule.read_bytes())

    def test_broken_requirement_fails_both_checks_and_blocks_reapproval(self):
        self.assertEqual(self.add(self.REQUIRES).returncode,0)
        self.token('primitive.color.cast-iron-900','#eeeeee')
        for result in (self.run_check(),self.run_check('--strict')):
            self.assertIn('ERROR   glossary/color/brass.md: requirement does not hold',result.stdout)
            self.assertEqual(result.returncode,1)
        before=self.rule.read_bytes()
        self.assertEqual(self.approve().returncode,2)
        self.assertEqual(before,self.rule.read_bytes())

    def test_malformed_conditions_fail(self):
        original=self.rule.read_text()
        for limit in ('-1','0','1','22','.nan','.inf','true','"4.5"','4.5, extra: 1','4.5, below: 7'):
            with self.subTest(limit=limit):
                self.rule.write_text(original)
                self.assertEqual(self.add(self.REQUIRES.replace('4.5',limit)).returncode,2)
                self.assertTrue(any('malformed' in e for e in check(self.root)[0]))
        self.rule.write_text(original)
        self.assertEqual(self.add(self.REQUIRES.replace('color.text','color.surface')).returncode,2)

    def test_broken_token_file_does_not_hide_a_changed_rule(self):
        self.rule.write_text(self.rule.read_text().replace('Never as a background.','Fine as a background.'))
        tokens=self.root/'tokens.json'; text=tokens.read_text()
        for bad in (text.replace('{primitive.color.cast-iron-900}','{nope}'),text.replace('"$value": "#b08d57"','"$value": "#000000", "$value": "#b08d57"')):
            tokens.write_text(bad); errors=check(self.root)[0]
            self.assertTrue(any('tokens.json' in e for e in errors)); self.assertTrue(any('content hash differs' in e for e in errors))

    def test_retirement_does_not_need_working_tokens(self):
        self.token('color.brand-accent','{nope}')
        self.assertEqual(self.approve('--status','deprecated').returncode,0)

    def test_same_colour_in_every_notation(self):
        def fp(typ,value): return token_fingerprint({'x-brand-token':'x'},{'x':{'$type':typ,'$value':value}})
        self.assertEqual(len({fp('color',v) for v in ('#abc','#AABBCC','#aabbccff')}),1)
        self.assertNotEqual(fp('color','#aabbcc'),fp('color','#aabbcc80'))
        self.assertEqual(fp('border',{'color':'#AABBCC'}),fp('border',{'color':'#aabbcc'}))
        self.assertEqual(fp('gradient',[{'color':'#AABBCC','position':0}]),fp('gradient',[{'color':'#aabbcc','position':0}]))
        self.assertNotEqual(fp('fontFamily','#ABC'),fp('fontFamily','#abc'))

    def test_later_entry_wins_on_equal_timestamps(self):
        self.approve(); self.rule.write_text(self.rule.read_text().replace('Never as a background.','Never as a backdrop.')); self.approve()
        self.assertEqual(check(self.root)[0],[])

    def test_wrong_shapes_are_reported_and_never_approved(self):
        original=self.rule.read_text()
        for line in ('x-brand-token-requires: false','x-brand-token-because: {}','x-brand-token-requires:',
                     'x-brand-token-requires: [{ contrast: [primitive.color.brass-500, color.surface], below: 4.5 }]'):
            with self.subTest(line=line):
                self.rule.write_text(original); done=self.add(line)
                self.assertEqual(done.returncode,2); self.assertNotIn('Traceback',done.stderr)
                self.assertTrue(any('brass.md' in e for e in check(self.root)[0]))
        for bad in ('42','[1]','{a: b}'):
            with self.subTest(depends=bad):
                self.rule.write_text(original.replace('x-brand-token-depends: [color.surface]','x-brand-token-depends: '+bad))
                done=self.approve(); self.assertEqual(done.returncode,2); self.assertNotIn('Traceback',done.stderr)
                self.assertTrue(any('must be a list of token paths' in e for e in check(self.root)[0]))

    def test_bad_token_declaration_does_not_hide_a_changed_rule_or_allow_approval(self):
        self.rule.write_text(self.rule.read_text().replace('Never as a background.','Fine as a background.'))
        index=self.root/'index.md'; text=index.read_text()
        for line in ('x-brand-tokens: ../outside.json','x-other: 1','x-brand-tokens: missing.json'):
            with self.subTest(line=line):
                index.write_text(text.replace('x-brand-tokens: tokens.json',line)); errors=check(self.root)[0]
                self.assertTrue(any('content hash differs' in e for e in errors)); self.assertGreater(len(errors),1)
                before=self.rule.read_bytes(); self.assertEqual(self.approve().returncode,2)
                self.assertEqual(before,self.rule.read_bytes())

    def test_unsupported_references_are_rejected(self):
        def problems(data): return TokenResolver(flatten_tokens(data)).problems()
        size={'$type':'dimension','$value':{'value':4,'unit':'px'}}
        self.assertIn('b',problems({'a':size,'b':{'$type':'dimension','$value':{'value':{'$ref':'#/a/$value/value'},'unit':'px'}}}))
        self.assertIn('b',problems({'a':size,'b':{'$ref':'#/a'}}))
        self.assertIn('g',problems({'a':{'x':size},'g':{'$extends':'{a}'}}))
        self.assertIn('a',problems({'a':{**size,'$extensions':['x']}}))
        self.assertEqual({},problems({'g':{'$root':size},'b':{'$value':'{g.$root}'}}))

    def test_alias_takes_target_type_before_group_type(self):
        tokens=flatten_tokens({'c':{'$type':'color','$value':'#ffffff'},'g':{'$type':'number','a':{'$value':'{c}'}}})
        self.assertEqual(TokenResolver(tokens).resolve('g.a')['type'],'color')

    def test_internal_root_token_stays_out_of_the_export(self):
        secret={'$type':'color','$value':'#123456','$extensions':{'x-brand-visibility':'internal'}}
        self.assertEqual(filter_tokens({'g':{'$root':secret}}),({'g':{}},1))

    def test_export_that_would_not_pass_is_refused_and_keeps_the_old_one(self):
        out=Path(self.tmp.name).resolve()/'public'; export(self.root.resolve(),out); before=(out/'tokens.json').read_text()
        p=self.root/'tokens.json'; data=json.loads(p.read_text())
        data['color']['text']['$extensions']={'x-brand-visibility':'internal'}; p.write_text(json.dumps(data))
        self.assertEqual(self.add(self.REQUIRES).returncode,0); self.assertEqual(check(self.root)[0],[])
        with self.assertRaisesRegex(ValueError,'would not pass'): export(self.root.resolve(),out)
        self.assertEqual(before,(out/'tokens.json').read_text())
        self.assertEqual(sorted(x.name for x in out.parent.iterdir()),['current','public'])


class PublicExportTests(unittest.TestCase):
    def test_discount_threshold_stays_out_of_the_public_export(self):
        # Visibility is per concept: an internal fact repeated in a public rule
        # would reach partners. Who decides holds the threshold; nothing public may.
        with tempfile.TemporaryDirectory() as td:
            out=Path(td).resolve()/'public'
            export((REPO/'example').resolve(),out)
            leaked=[str(f.relative_to(out)) for f in out.rglob('*') if f.is_file() and '8 %' in f.read_text(encoding='utf-8')]
            self.assertEqual(leaked,[])


if __name__=='__main__':
    unittest.main()
