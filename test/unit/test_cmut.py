"""test/cmut/run.py's Reach: which tests a mutant runs, from each test's gcov counts of the original. Selection only
saves time: it must keep every test that can see the mutant."""
import pathlib
import runpy

Reach = runpy.run_path(str(pathlib.Path(__file__).resolve().parents[1]/'cmut/run.py'))['Reach']  # its imports: stdlib alone

SOURCE = '''int f(int v) {
    int n = g(v); /* a comment
                     over two lines */
    int r = v == 0 && !n ? 0 :
            n > 5 ? n
                  : 1;
    s("http://x", n);
    switch (r) {
    case 1:
        return 2;
    case 2: n = v ? 3 :
            4;
    }
    int w = r ?
            /* why */
            n :
            0;
    return r + w;
}
'''
CODE = {2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 16, 17, 18}  # SOURCE's lines that compile to code, as gcov lists them


def chosen(runs, line, source=SOURCE, code=CODE):
    """The tests Reach gives a mutant on line (None: all of them); runs maps each test to the lines its run counted, or
    None for a test whose run left no counts (it never loaded the library)."""
    reach = Reach({name: (set(), set()) if ran is None else (code, ran) for name, ran in runs.items()},
                  [{'id': 'm', 'line': line, 'old': 'x'}], source)
    return reach.tests('m')


def test_a_mutant_runs_the_tests_that_ran_its_line_and_no_others():
    assert chosen({'a': {2, 7, 18}, 'b': {2, 18}}, 7) == {'a'}


def test_a_test_that_left_no_counts_runs_for_every_mutant():
    # it compiled the source itself and ran it as a child (test_bt_handover.py's real pipeline): gcov saw nothing
    assert chosen({'mocked': {2, 7, 18}, 'child': None}, 7) == {'mocked', 'child'}


def test_a_line_of_a_statement_written_over_several_lines_brings_the_statement_s_tests():
    # gcov credits a line of a ternary only to the runs that took its branch: 'five' evaluated line 4's condition too
    runs = {'zero': {2, 4, 7, 18}, 'five': {2, 5, 7, 18}, 'one': {2, 6, 7, 18}, 'other': {2, 18}}
    assert chosen(runs, 4) == chosen(runs, 5) == chosen(runs, 6) == {'zero', 'five', 'one'}


def test_a_statement_ends_at_its_semicolon_whatever_comment_or_string_follows():
    assert chosen({'a': {2, 18}, 'b': {4, 18}}, 2) == {'a'}  # its comment's two lines aren't code that runs on
    assert chosen({'a': {7, 18}, 'b': {8, 18}}, 7) == {'a'}  # "http://x" is a string, not a comment that would cut the line


def test_a_ternary_s_arm_alone_on_its_line_or_after_a_case_label_or_a_comment_goes_on_with_its_statement():
    runs = {'r': {14, 16, 18}, 'zero': {17, 18}, 'other': {18}}  # 'zero' took the last arm: gcov credits it that line alone
    assert chosen(runs, 14) == chosen(runs, 16) == chosen(runs, 17) == {'r', 'zero'}
    assert chosen({'three': {11, 18}, 'four': {12, 18}}, 12) == {'three', 'four'}


def test_lines_are_numbered_as_gcov_numbers_them():
    # a form feed doesn't end a line, and a string continued over two lines keeps them
    tail = '    return v ?\n        1 : 2;\n}\n'
    assert chosen({'one': {3}, 'two': {4}}, 3, 'int f(int v) {\n\f    s(1);\n' + tail, {2, 3, 4}) == {'one', 'two'}
    assert chosen({'one': {4}, 'two': {5}}, 4, 'int f(int v) {\n    s("a\\\n b");\n' + tail, {2, 3, 4, 5}) == {'one', 'two'}


def test_a_line_no_test_ran_a_case_label_or_a_line_with_no_code_runs_them_all():
    runs = {'a': {2, 7, 9, 18}}
    assert chosen(runs, 10) is None and chosen(runs, 9) is None and chosen(runs, 3) is None
