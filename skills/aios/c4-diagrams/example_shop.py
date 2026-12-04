"""Worked example: the three C4 levels of a web shop adding parcel tracking.

The shop, its containers and its components are invented: the example shows the layout
calls, not anyone's architecture. Copy its shape into a per-note script.

Run: python3 -I <path-to-this-skill>/example_shop.py <out-dir>
Writes l1.svg.html, l2.svg.html and l3.svg.html.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from c4svg import Svg  # noqa: E402


def level1():
    s = Svg('s1', 1000, 800, 'C4 system context view of the web shop')
    s.person(165, 52, 190, 100, 'Customer', ['Buys online and', 'follows the parcel.'])
    s.box(50, 240, 230, 240, 'Web shop', 'Software System', ['Catalogue, orders,', 'payments and parcel', 'tracking.'], 'system')
    s.box(720, 240, 240, 100, 'Payment provider', 'Software System', ['Charges cards.'], 'ext')
    s.box(720, 380, 240, 100, 'Email service', 'Software System', ['Delivers transactional', 'email.'], 'ext')
    s.box(50, 580, 230, 100, 'Carrier tracking', 'Software System', ['The carrier\'s parcel', 'status service.'], 'ext')
    s.edge([(165, 152), (165, 239)], False, ['Orders, and follows', 'the parcel'], '', 175, 192, 'start')
    s.edge([(280, 290), (719, 290)], False, ['Takes card payments'], '', 500, 280)
    s.edge([(280, 430), (719, 430)], False, ['Sends order emails'], '', 500, 420)
    s.edge([(165, 480), (165, 579)], True, ['Fetches parcel status'], '', 175, 534, 'start')
    s.legend(750, '[System Context] Web shop', 'Who and what parcel tracking involves.', [('system', 'software system')], designed_box=False)
    return s.done()


def level2():
    s = Svg('s2', 1100, 1000, 'C4 container view of the web shop')
    s.boundary(200, 170, 560, 520, 'Web shop', 'Software System', 748, 662, 'end')
    s.person(300, 52, 190, 90, 'Customer', ['Buys online.'])
    s.box(230, 200, 240, 110, 'Web app', 'Container: single-page app', ['Catalogue, basket', 'and order pages.'], 'container')
    s.box(230, 400, 240, 110, 'API', 'Container: web service', ['Orders, payments,', 'email and tracking.'], 'container')
    s.cyl(580, 400, 170, 100, 'Database', 'Container: relational', ['Orders and', 'customers.'], 'container')
    s.box(820, 220, 220, 100, 'Payment provider', 'Software System', ['Charges cards.'], 'ext')
    s.box(820, 560, 220, 100, 'Email service', 'Software System', ['Delivers email.'], 'ext')
    s.box(240, 760, 220, 100, 'Carrier tracking', 'Software System', ['Parcel status.'], 'ext')
    s.edge([(300, 142), (300, 199)], False, ['Orders, follows', 'the parcel'], 'HTTPS', 310, 166, 'start')
    s.edge([(350, 310), (350, 399)], False, ['Places orders,', 'reads status'], 'JSON/HTTPS', 358, 342, 'start')
    s.edge([(470, 450), (579, 450)], False, ['Reads, writes'], 'SQL', 525, 430)
    s.edge([(450, 399), (450, 360), (930, 360), (930, 321)], False, ['Takes card payments'], 'HTTPS', 690, 336)
    s.edge([(400, 510), (400, 610), (819, 610)], False, ['Sends order emails'], 'HTTPS', 610, 586)
    s.edge([(300, 510), (300, 759)], True, ['Fetches', 'parcel status'], 'HTTPS', 292, 720, 'end')
    s.legend(950, '[Container] Web shop', 'What runs for the shop, and what it calls.', [('container', 'container')])
    return s.done()


def level3():
    s = Svg('s3', 1200, 1040, 'C4 component view of the API')
    s.boundary(200, 150, 560, 560, 'API', 'Container: web service', 748, 690, 'end')
    s.box(330, 20, 240, 90, 'Web app', 'Container: single-page app', ['Catalogue, basket, orders.'], 'container')
    s.box(240, 200, 200, 100, 'orders', 'Component: module', ['Places and', 'lists orders.'], 'component')
    s.box(520, 200, 200, 100, 'payments', 'Component: module', ['Charges the card', 'through the provider.'], 'component')
    s.box(240, 400, 200, 100, 'tracking', 'Component: module', ['Reads parcel status', 'from the carrier.'], 'designed')
    s.box(520, 400, 200, 100, 'notifications', 'Component: module', ['Sends order', 'emails.'], 'component')
    s.box(860, 200, 220, 100, 'Payment provider', 'Software System', ['Charges cards.'], 'ext')
    s.box(860, 400, 220, 100, 'Email service', 'Software System', ['Delivers email.'], 'ext')
    s.cyl(240, 790, 200, 100, 'Database', 'Container: relational', ['Orders and', 'customers.'], 'container')
    s.box(520, 790, 200, 100, 'Carrier tracking', 'Software System', ['Parcel status.'], 'ext')
    s.edge([(390, 110), (390, 199)], False, ['Places orders,', 'reads status'], 'JSON/HTTPS', 398, 142, 'start')
    s.edge([(440, 250), (519, 250)], False, ['Charges'], '', 480, 240)
    s.edge([(340, 300), (340, 399)], True, ['Asks for', 'parcel status'], '', 332, 342, 'end')
    s.edge([(420, 300), (420, 350), (600, 350), (600, 399)], False, ['Sends the confirmation'], '', 510, 340)
    s.edge([(720, 250), (859, 250)], False, ['Takes payments'], 'HTTPS', 790, 228)
    s.edge([(720, 450), (859, 450)], False, ['Sends emails'], 'HTTPS', 790, 428)
    s.edge([(240, 280), (220, 280), (220, 840), (239, 840)], False, ['Reads and', 'writes orders'], 'SQL', 228, 590, 'start')
    s.edge([(420, 500), (420, 750), (620, 750), (620, 789)], True, ['Fetches parcel status'], 'HTTPS', 520, 724)
    s.legend(990, '[Component] API', 'The modules parcel tracking touches.', [('component', 'component'), ('container', 'container')])
    return s.done()


if __name__ == '__main__':
    out = sys.argv[1]
    for i, f in enumerate((level1, level2, level3), 1):
        pathlib.Path(out, f'l{i}.svg.html').write_text(f(), encoding='utf-8')
