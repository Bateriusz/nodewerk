"""Synthetic textual controls only. None of these strings is a DXC output."""
import itertools
import random
import re
import subprocess
import tempfile
from pathlib import Path
import unittest
from nw144_slice_spike import compare, exact_tracked_file, module, once, Unsupported

# A deliberately small DXIL-shaped listing: packed inputs, near/far branch,
# winner PHI, chart address/load, FP operations, and a single final store.
SHIPPING = '''
; Synthetic text; not compiled or validatable DXIL evidence.
target triple = "dxil-ms-dx"
%dx.types.Handle = type { i8* }
@literal = private constant [5 x i8] c";%12x"
define void @CSMain() {
  %1 = call %dx.types.Handle @dx.op.createHandle(i32 57, i8 1, i32 0, i32 0, i1 false)
  %2 = call i32 @loadPacked(i32 8)
  %3 = call i32 @loadPacked(i32 12)
  %4 = icmp slt i32 %2, %3
  br i1 %4, label %5, label %6
; <label>:5 ; preds = %0
  %7 = call i32 @winner(i32 %2, i32 %3)
  br label %8
; <label>:6 ; preds = %0
  br label %8
; <label>:8 ; preds = %5, %6
  %9 = phi i32 [ %7, %5 ], [ 0, %6 ]
  %10 = add i32 %9, 3
  %11 = and i32 %10, 15
  %12 = call i32 @loadChart(i32 %11)
  %13 = uitofp i32 %12 to float
  %14 = fmul fast float %13, 0x3FE0000000000000
  %15 = fadd fast float %14, 1.000000e+00
  %16 = fdiv fast float %14, %15
  %17 = bitcast float %16 to i32
  %18 = add i32 %17, 1
  %19 = add i32 %17, 2
  call void @dx.op.bufferStore.i32(i32 69, %dx.types.Handle %1, i32 0, i32 undef, i32 %17, i32 %18, i32 %19, i32 1065353216, i8 15)
  ret void
}
define i32 @winner(i32 %1, i32 %2) {
  %3 = icmp sle i32 %1, %2
  %4 = select i1 %3, i32 1, i32 2
  ret i32 %4
}
declare i32 @loadPacked(i32)
declare i32 @loadChart(i32)
declare %dx.types.Handle @dx.op.createHandle(i32, i8, i32, i32, i1)
declare void @dx.op.bufferStore.i32(i32, %dx.types.Handle, i32, i32, i32, i32, i32, i32, i8)
!dx.shaderModel = !{!0}
!dx.resources = !{!1}
!dx.entryPoints = !{!2}
!0 = !{!"cs", i32 6, i32 0}
!1 = !{i32 0, !"a; %77"}
!2 = !{void ()* @CSMain}
'''
SWIZZLE = SHIPPING.replace('i32 %17, i32 %18, i32 %19, i32 1065353216',
                           'i32 %19, i32 %18, i32 %17, i32 1065353216')
WITNESS = SHIPPING.replace('i32 %19, i32 1065353216', 'i32 %19, i32 %11')
WITNESS_DEF = next(line for line in module(SHIPPING).entry_lines if ' = and i32 ' in line)


class StrictSliceTest(unittest.TestCase):
    def test_quoted_mangled_helper(self):
        # Actual DXC uses escaped MSVC-style symbol names; never erase them.
        helper = r'@"\01?winner@@YAHHH@Z"'
        s = SHIPPING.replace('@winner(', helper + '(')
        o = SWIZZLE.replace('@winner(', helper + '(')
        self.assertEqual(compare(s, o, (2,1,0,3)).status, 'STRUCTURAL_MATCH')
        self.assertEqual(compare(s, o.replace('winner@@', 'other@@'), (2,1,0,3)).status, 'MISMATCH')
        self.assertEqual(compare(s, o.replace('icmp sle', 'icmp sgt'), (2,1,0,3)).status, 'MISMATCH')

    def terminal_pair(self):
        s = SHIPPING.replace('%18 = add i32 %17, 1', '%18 = bitcast float %15 to i32').replace(
            '%19 = add i32 %17, 2', '%19 = bitcast float %14 to i32')
        o = s.replace('%17 = bitcast float %16 to i32', '%17 = bitcast float %14 to i32').replace(
            '%19 = bitcast float %14 to i32', '%19 = bitcast float %16 to i32')
        return s, o

    def test_terminal_rgb_bitcasts_opt_in(self):
        s, o = self.terminal_pair()
        self.assertEqual(compare(s, o, (2,1,0,3)).status, 'MISMATCH')
        v = compare(s, o, (2,1,0,3), allow_terminal_rgb_bitcasts=True)
        self.assertEqual(v.status, 'STRUCTURAL_MATCH', v.reason)
        self.assertIn('single-use terminal RGB', v.reason)

    def test_terminal_rgb_bitcasts_reject_wrong_input(self):
        s, o = self.terminal_pair()
        v = compare(s, o.replace('%17 = bitcast float %14', '%17 = bitcast float %13'),
                    (2,1,0,3), allow_terminal_rgb_bitcasts=True)
        self.assertEqual(v.status, 'MISMATCH', v.reason)

    def test_terminal_rgb_bitcasts_reject_wrong_map(self):
        s, o = self.terminal_pair()
        for mapping in ((1,2,0,3), (0,1,2,3)):
            self.assertEqual(compare(s,o,mapping,allow_terminal_rgb_bitcasts=True).status,'MISMATCH')

    def test_terminal_rgb_bitcasts_reject_non_rgb_use(self):
        s, o = self.terminal_pair()
        for other_use in ('i32 %17', 'i32 %19'):
            def change(x):
                return x.replace('i32 1065353216, i8 15)', other_use + ', i8 15)')
            v = compare(change(s), change(o), (2,1,0,3), allow_terminal_rgb_bitcasts=True)
            self.assertEqual(v.status, 'MISMATCH', v.reason)
        # The exact same extra consumer on both sides must still block the
        # endpoint exception, rather than hide a changed operand value.
        def extra(x):
            return x.replace('  call void @dx.op.bufferStore', '  %20 = add i32 %17, 1\n  call void @dx.op.bufferStore')
        self.assertEqual(compare(extra(s), extra(o), (2,1,0,3), allow_terminal_rgb_bitcasts=True).status, 'MISMATCH')

    def test_terminal_rgb_bitcasts_reject_named_and_quoted_alpha_alias(self):
        # %red and %"red" refer to the same named LLVM local. A reordered
        # bitcast would also change this independent, unpermuted alpha word.
        s, o = self.terminal_pair()
        def with_alpha(x, operand):
            return (x.replace('%17', '%red')
                    .replace('  call void @dx.op.bufferStore',
                             f'  %alpha = add i32 {operand}, 1\n  call void @dx.op.bufferStore')
                    .replace('i32 1065353216, i8 15)', 'i32 %alpha, i8 15)'))
        for operand in ('%red', '%"red"', r'%"r\65d"'):
            with self.subTest(operand=operand):
                v = compare(with_alpha(s, operand), with_alpha(o, operand), (2,1,0,3),
                            allow_terminal_rgb_bitcasts=True)
                self.assertEqual(v.status, 'MISMATCH', v.reason)

    def test_terminal_rgb_bitcasts_reject_zero_padded_extra_alpha_use(self):
        # LLVM accepts %017 as slot %17. A spelling-specific use counter
        # would miss this extra consumer without the pre-normalization check.
        s, o = self.terminal_pair()
        def with_alpha(x):
            return (x.replace('  call void @dx.op.bufferStore',
                              '  %alpha = add i32 %017, 1\n  call void @dx.op.bufferStore')
                    .replace('i32 1065353216, i8 15)', 'i32 %alpha, i8 15)'))
        v = compare(with_alpha(s), with_alpha(o), (2,1,0,3), allow_terminal_rgb_bitcasts=True)
        self.assertEqual(v.status, 'MISMATCH', v.reason)

    def test_terminal_rgb_bitcasts_reject_adjacent_numeric_use_feeding_alpha(self):
        # LLVM accepts type and operand without a space. The raw SSA ID must
        # not evade use counting merely because normalization did not see it.
        s, o = self.terminal_pair()
        def with_alpha(x, operand):
            return (x.replace('  call void @dx.op.bufferStore',
                              f'  %alpha = add {operand}, 1\n  call void @dx.op.bufferStore')
                    .replace('i32 1065353216, i8 15)', 'i32 %alpha, i8 15)'))
        for operand in ('i32%17', 'i32%19', 'i32%017'):
            with self.subTest(operand=operand):
                a, b = with_alpha(s, operand), with_alpha(o, operand)
                self.assertEqual(compare(a, a).status, 'STRUCTURAL_MATCH')
                self.assertEqual(compare(a, b, (2,1,0,3),
                                         allow_terminal_rgb_bitcasts=True).status, 'MISMATCH')

    def test_terminal_rgb_bitcasts_ignore_digits_inside_literal_names(self):
        # The residual-token guard must inspect LLVM syntax, not the quoted
        # bytes of global symbols or comments inside the entry function.
        s, o = self.terminal_pair()
        def literal(x):
            return x.replace('@winner(', '@"winner%17"(').replace(
                '  ret void', '  ret void ; i32%17')
        self.assertEqual(compare(literal(s), literal(o), (2,1,0,3),
                                 allow_terminal_rgb_bitcasts=True).status, 'STRUCTURAL_MATCH')

    def test_terminal_rgb_bitcasts_require_numbered_calibration(self):
        s, o = self.terminal_pair()
        # Even with no extra consumer, a named bitcast input/output is not
        # the calibrated stock endpoint. Unknown quoted locals in CSMain
        # also preclude the opt-in rule; ordinary exact comparison survives.
        for old, new in (('%17', '%red'), ('%14', '%shade'),
                         ('%10', '%"address"')):
            with self.subTest(new=new):
                a, b = s.replace(old, new), o.replace(old, new)
                self.assertEqual(compare(a, a).status, 'STRUCTURAL_MATCH')
                self.assertEqual(compare(a, b, (2,1,0,3),
                                         allow_terminal_rgb_bitcasts=True).status, 'MISMATCH')

    def test_terminal_rgb_bitcasts_preserve_arithmetic_and_control(self):
        s, o = self.terminal_pair()
        for a,b in (('fmul fast float','fmul float'), ('icmp slt i32 %2, %3','icmp sle i32 %2, %3'),
                    ('i32 0, i32 undef, i32 %17','i32 4, i32 undef, i32 %17'),
                    ('!1 = !{i32 0,','!1 = !{i32 1,'),('icmp sle i32 %1, %2','icmp sgt i32 %1, %2')):
            self.assertIn(a,o)
            v = compare(s,o.replace(a,b,1),(2,1,0,3),allow_terminal_rgb_bitcasts=True)
            self.assertEqual(v.status,'MISMATCH',v.reason)

    def test_terminal_rgb_bitcasts_not_general_reordering(self):
        s, o = self.terminal_pair()
        def split(x):
            return x.replace('  %18 = bitcast', '  %20 = add i32 %10, 2\n  %18 = bitcast')
        self.assertEqual(compare(split(s),split(o),(2,1,0,3),allow_terminal_rgb_bitcasts=True).status,'MISMATCH')

    def test_self(self):
        self.assertEqual(compare(SHIPPING, SHIPPING).status, 'STRUCTURAL_MATCH')

    def test_endpoint_swizzle(self):
        self.assertEqual(compare(SHIPPING, SWIZZLE, (2,1,0,3)).status, 'STRUCTURAL_MATCH')
        self.assertEqual(compare(SHIPPING, SWIZZLE).status, 'MISMATCH')

    def test_live_chart_index(self):
        verdict = compare(SHIPPING, WITNESS, (0,1,2,'live'), WITNESS_DEF)
        self.assertEqual(verdict.status, 'STRUCTURAL_MATCH', verdict.reason)
        self.assertEqual(verdict.witness_path[-1], WITNESS_DEF)
        self.assertTrue(any('loadChart' in line for line in verdict.witness_path))

    def test_numbered_renaming_including_forward_edges(self):
        # Renumber only unquoted fixture IR locals/labels; preserve quoted bytes.
        lines = []
        for line in SWIZZLE.splitlines():
            if line.startswith('@literal') or line.startswith('!') or line.startswith('; Synthetic'):
                lines.append(line)
            else:
                line = re.sub(r'%(\d+)\b', lambda m: '%' + str(int(m[1])+100), line)
                line = re.sub(r'<label>:(\d+)\b', lambda m: '<label>:' + str(int(m[1])+100), line)
                lines.append(line)
        self.assertEqual(compare(SHIPPING, '\n'.join(lines), (2,1,0,3)).status, 'STRUCTURAL_MATCH')

    def test_explicit_block_spelling(self):
        obs = re.sub(r'; <label>:(\d+) ; preds =.*', r'\1:', SWIZZLE)
        self.assertEqual(compare(SHIPPING, obs, (2,1,0,3)).status, 'STRUCTURAL_MATCH')

    def test_clip(self):
        self.reject('icmp slt i32 %2, %3', 'icmp sle i32 %2, %3')

    def test_clip_operand(self):
        self.reject('call i32 @loadPacked(i32 12)', 'call i32 @loadPacked(i32 16)')

    def test_branch_reachability(self):
        self.reject('br i1 %4, label %5, label %6', 'br i1 %4, label %6, label %5')

    def test_winner_helper(self):
        self.reject('icmp sle i32 %1, %2', 'icmp slt i32 %1, %2')

    def test_call_argument(self):
        self.reject('@winner(i32 %2, i32 %3)', '@winner(i32 %3, i32 %2)')

    def test_phi_edge(self):
        self.reject('[ %7, %5 ], [ 0, %6 ]', '[ %7, %6 ], [ 0, %5 ]')

    def test_hit_coordinate(self):
        self.reject('add i32 %9, 3', 'add i32 %9, 4')

    def test_tap_index(self):
        self.reject('and i32 %10, 15', 'and i32 %10, 7')

    def test_loaded_byte_address(self):
        self.reject('@loadChart(i32 %11)', '@loadChart(i32 %10)')

    def test_tone_operation(self):
        self.reject('fdiv fast float %14, %15', 'fdiv fast float %15, %14')

    def test_fp_flag(self):
        self.reject('fmul fast float', 'fmul float')

    def test_fp_constant(self):
        self.reject('0x3FE0000000000000', '0x3FE0000000000001')

    def test_resource_binding(self):
        self.reject('i8 1, i32 0, i32 0, i1 false', 'i8 1, i32 1, i32 0, i1 false')

    def test_store_address(self):
        self.reject('%dx.types.Handle %1, i32 0, i32 undef', '%dx.types.Handle %1, i32 4, i32 undef')

    def test_resource_metadata(self):
        self.reject('!1 = !{i32 0,', '!1 = !{i32 1,')

    def test_quoted_text_is_not_renamed_or_stripped(self):
        self.reject('!"a; %77"', '!"a; %88"')
        self.reject('c";%12x"', 'c";%13x"')

    def test_unsupported_store_mask(self):
        self.assertEqual(compare(SHIPPING, SWIZZLE.replace('i8 15)', 'i8 7)'), (2,1,0,3)).status, 'INCONCLUSIVE')

    def test_second_sink(self):
        line = next(l for l in SWIZZLE.splitlines() if l.strip().startswith('call void @dx.op.bufferStore.i32'))
        self.assertEqual(compare(SHIPPING, SWIZZLE.replace(line, line+'\n'+line), (2,1,0,3)).status, 'INCONCLUSIVE')

    def test_unknown_sink(self):
        self.assertEqual(compare(SHIPPING, SWIZZLE.replace('@dx.op.bufferStore.i32', '@dx.op.rawBufferStore.i32'), (2,1,0,3)).status, 'INCONCLUSIVE')

    def test_absent_required_metadata(self):
        self.assertEqual(compare(SHIPPING, SWIZZLE.replace('!dx.resources = !{!1}', ''), (2,1,0,3)).status, 'INCONCLUSIVE')

    def test_diagnostic_only_value(self):
        # Same extra computation in both modules, but absent from shipping's
        # def-use chain: should not be accepted as shipping-live.
        ship = SHIPPING.replace('  call void @dx.op.bufferStore', '  %20 = add i32 %2, 99\n  call void @dx.op.bufferStore')
        obs = ship.replace('i32 %19, i32 1065353216', 'i32 %19, i32 %20')
        ident = next(l for l in module(ship).entry_lines if '99' in l)
        self.assertEqual(compare(ship, obs, (0,1,2,'live'), ident).status, 'INCONCLUSIVE')

    def test_wrong_expected_witness(self):
        self.assertEqual(compare(SHIPPING, WITNESS, (0,1,2,'live'), 'not the definition').status, 'INCONCLUSIVE')

    def test_missing_expected_witness(self):
        self.assertEqual(compare(SHIPPING, WITNESS, (0,1,2,'live')).status, 'INCONCLUSIVE')

    def test_diag_cannot_repeat_color(self):
        obs = SHIPPING.replace('i32 %19, i32 1065353216', 'i32 %19, i32 %17')
        ident = next(l for l in module(SHIPPING).entry_lines if 'bitcast float' in l)
        self.assertEqual(compare(SHIPPING, obs, (0,1,2,'live'), ident).status, 'INCONCLUSIVE')

    def test_map_cannot_drop_rgb(self):
        self.assertEqual(compare(SHIPPING, SHIPPING, (0,0,0,3)).status, 'INCONCLUSIVE')

    def test_noop_observer(self):
        s = SHIPPING.replace('i32 %17, i32 %18, i32 %19, i32 1065353216', 'i32 %17, i32 %18, i32 %17, i32 1065353216')
        self.assertEqual(compare(s, s, (2,1,0,3)).status, 'INCONCLUSIVE')

    def test_reserved_canonical_marker(self):
        self.assertEqual(compare(SHIPPING, SHIPPING.replace('%17', '%#17')).status, 'INCONCLUSIVE')

    def test_exact_anchor(self):
        self.assertEqual(once('a1b', '1', '2'), 'a2b')
        for bad in ('abc', 'a11b'):
            with self.assertRaises(Unsupported):
                once(bad, '1', '2')

    def test_bad_legacy_label_is_not_ignored(self):
        obs = SWIZZLE.replace('; <label>:5 ; preds = %0', '; <label>:5 unexpected')
        self.assertEqual(compare(SHIPPING, obs, (2,1,0,3)).status, 'INCONCLUSIVE')

    def test_all_rgb_permutations(self):
        from nw144_slice_spike import module
        ordinary = ('i32 %17', 'i32 %18', 'i32 %19')
        for order in itertools.permutations(range(3)):
            obs = SHIPPING.replace(', '.join(ordinary), ', '.join(ordinary[i] for i in order))
            v = compare(SHIPPING, obs, (*order,3))
            self.assertEqual(v.status, 'STRUCTURAL_MATCH', (order, v))
            self.assertEqual(module(obs).store_args[8], 'i8 15')

    def test_100_random_renumberings_and_semantic_mutations(self):
        # Independent deterministic metamorphic stress test: non-monotone
        # numbering and a changed winner/helper must not hide a difference.
        rng = random.Random(144)
        for _ in range(100):
            new = dict(zip(range(21), rng.sample(range(100, 1000), 21)))
            lines = []
            for line in SWIZZLE.splitlines():
                if line.startswith(('@literal', '!', '; Synthetic')):
                    lines.append(line)
                    continue
                line = re.sub(r'%(\d+)\b', lambda m: '%' + str(new[int(m[1])]), line)
                line = re.sub(r'<label>:(\d+)\b', lambda m: '<label>:' + str(new[int(m[1])]), line)
                lines.append(line)
            obs = '\n'.join(lines)
            self.assertEqual(compare(SHIPPING, obs, (2,1,0,3)).status, 'STRUCTURAL_MATCH')
            self.assertEqual(compare(SHIPPING, obs.replace('icmp sle', 'icmp sgt'), (2,1,0,3)).status,
                             'MISMATCH')

    def test_literal_git_bytes_not_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                subprocess.run(['git', '-C', str(repo), *args], check=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            git('init', '-q')
            git('config', 'user.email', 'scratch@example.invalid')
            git('config', 'user.name', 'Scratch fixture')
            git('config', 'core.autocrlf', 'false')
            path = repo / 'fixture.txt'
            path.write_bytes(b'a\nb\n')
            git('add', 'fixture.txt')
            git('commit', '-qm', 'literal test fixture')
            self.assertEqual(len(exact_tracked_file(repo, 'fixture.txt')['blob']), 40)
            path.write_bytes(b'a\r\nb\r\n')
            with self.assertRaisesRegex(Unsupported, 'not literal Git bytes'):
                exact_tracked_file(repo, 'fixture.txt')

    def reject(self, before, after):
        self.assertIn(before, SWIZZLE)
        v = compare(SHIPPING, SWIZZLE.replace(before, after, 1), (2,1,0,3))
        self.assertEqual(v.status, 'MISMATCH', v.reason)


if __name__ == '__main__':
    unittest.main()
