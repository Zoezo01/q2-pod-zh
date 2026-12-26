"""End to end, a choice in Appearance the flash refuses to save: a message says so, and the row, the screen and the next start all
stay on the saved choice; once the flash takes saves again the same tap goes on from there. The Q2 is test_e2e_system's."""
import pytest

from test_e2e_system import appearance, home, ink, q2, red  # noqa: F401 (q2)
from test_setup import toasts

REFUSED = ['Could not save setting']


def refuse(q2, refused):  # noqa: F811
    """config.ini takes no write, as on a full or read-only flash, or takes them again."""
    if refused:
        q2.put = lambda *_: -1
    else:
        del q2.put


def look(q2, w):  # noqa: F811
    """What the screen shows of these choices: Home's width, the accent's red and the paper."""
    return q2.screen.at(w['list_view_home'])[2], red(q2), ink(q2)


@pytest.mark.parametrize('pages, tap, row, saved, chosen', [
    (['Home Screen'], 'Layout', 'Layout', 'Split', 'Full'),
    (['Light Mode'], 'Light Mode', 'Light Mode', 'Off', 'On'),
    (['Accent'], 'Crimson', 'Accent', None, 'Crimson'),
])
def test_a_refused_look_stays_as_saved_on_its_row_the_screen_and_the_next_start(q2, pages, tap, row, saved, chosen):  # noqa: F811
    def opened():
        """Appearance, then the choice's page."""
        appearance(q2)
        for page in pages:
            q2.screen.click(page)

    def reading():
        """The choice as its row says it: on its own page, or for an accent on Appearance."""
        if row == 'Accent':
            q2.screen.back()
        return q2.screen.row(row).partition(': ')[2]

    w = home(q2)
    said, before, ini = toasts(q2), look(q2, w), dict(q2.flash.ini)
    appearance(q2)
    saved = saved or q2.screen.row(row).partition(': ')[2]
    opened()
    refuse(q2, True)
    q2.screen.click(tap)
    assert said == REFUSED and reading() == saved and look(q2, w) == before
    opened()
    assert reading() == saved  # and as its page opens again
    refuse(q2, False)
    assert q2.flash.ini == ini

    q2.power_on()
    w, said = home(q2), toasts(q2)
    assert look(q2, w) == before
    opened()
    q2.screen.click(tap)
    assert reading() == chosen and said == []  # one step on from the saved choice
    after = look(q2, w)
    assert after != before
    q2.power_on()
    assert look(q2, home(q2)) == after


def test_time_only_on_home_refused_leaves_the_title_as_it_was(q2):  # noqa: F811
    appearance(q2, 'Status Bar')
    before, said = q2.screen.row('Time in Title'), toasts(q2)
    refuse(q2, True)
    for _ in range(3):
        q2.screen.click('Time in Title')
    assert said == REFUSED * 3 and q2.screen.row('Time in Title') == before
    refuse(q2, False)
    q2.screen.click('Time in Title')
    after = q2.screen.row('Time in Title')
    assert after != before
    q2.power_on()
    appearance(q2, 'Status Bar')
    assert q2.screen.row('Time in Title') == after
