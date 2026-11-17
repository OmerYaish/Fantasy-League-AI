"""Curated identities of Sport5 Champions League teams for matching against UEFA club names.

Sport5 names teams in Hebrew and gives no country, so each team id is paired with its Hebrew name (to
detect id reuse), its country as UEFA spells it, and the English names it may appear under. Matching
still requires exactly one UEFA club with one of these names in that country.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TeamIdentity:
    sport5_name: str
    country: str
    names: tuple[str, ...]


SPORT5_TEAM_IDENTITIES: dict[int, TeamIdentity] = {
    141: TeamIdentity("מנצ`סטר יונייטד", "England", ("Manchester United", "Man Utd", "Man United")),
    143: TeamIdentity("ריאל מדריד", "Spain", ("Real Madrid",)),
    145: TeamIdentity("אתלטיקו מדריד", "Spain", ("Atlético de Madrid", "Atletico Madrid", "Atleti")),
    147: TeamIdentity("מנצ`סטר סיטי", "England", ("Manchester City", "Man City")),
    148: TeamIdentity("ברצלונה", "Spain", ("Barcelona", "FC Barcelona")),
    149: TeamIdentity("שחטאר דונייצק", "Ukraine", ("Shakhtar Donetsk", "Shakhtar")),
    153: TeamIdentity("אינטר", "Italy", ("Inter", "Internazionale", "Inter Milan")),
    155: TeamIdentity("ארסנל", "England", ("Arsenal",)),
    156: TeamIdentity("באיירן מינכן", "Germany", ("Bayern München", "Bayern Munich")),
    158: TeamIdentity("לאנס", "France", ("Lens", "RC Lens")),
    159: TeamIdentity("נאפולי", "Italy", ("Napoli",)),
    162: TeamIdentity("פ.ס.ז`", "France", ("Paris Saint-Germain", "Paris", "PSG")),
    164: TeamIdentity("פורטו", "Portugal", ("Porto", "FC Porto")),
    166: TeamIdentity("לייפציג", "Germany", ("RB Leipzig", "Leipzig")),
    167: TeamIdentity("בורוסיה דורטמונד", "Germany", ("Borussia Dortmund", "B. Dortmund", "Dortmund")),
    168: TeamIdentity("פיינורד", "Netherlands", ("Feyenoord",)),
    171: TeamIdentity("פ.ס.וו איינדהובן", "Netherlands", ("PSV Eindhoven", "PSV")),
    172: TeamIdentity("גלאטסראיי", "Türkiye", ("Galatasaray",)),
    199: TeamIdentity("ליברפול", "England", ("Liverpool",)),
    200: TeamIdentity("אסטון וילה", "England", ("Aston Villa",)),
    202: TeamIdentity("קלאב ברוז`", "Belgium", ("Club Brugge",)),
    204: TeamIdentity("ליל", "France", ("Lille", "LOSC Lille", "LOSC")),
    206: TeamIdentity("שטוטגרט", "Germany", ("Stuttgart", "VfB Stuttgart")),
    209: TeamIdentity("ספורטינג ליסבון", "Portugal", ("Sporting CP", "Sporting Lisbon")),
    236: TeamIdentity("ויאריאל", "Spain", ("Villarreal",)),
    244: TeamIdentity("סלביה פראג", "Czechia", ("Slavia Praha", "Slavia Prague")),
    248: TeamIdentity("בודה/גלימט", "Norway", ("Bodø/Glimt",)),
    286: TeamIdentity("בטיס", "Spain", ("Real Betis", "Betis")),
    287: TeamIdentity("רומא", "Italy", ("Roma", "AS Roma")),
    288: TeamIdentity("פנרבחצ`ה", "Türkiye", ("Fenerbahçe",)),
    289: TeamIdentity("א.א.ק אתונה", "Greece", ("AEK Athens", "AEK")),
    290: TeamIdentity("לאסק לינץ", "Austria", ("LASK", "LASK Linz")),
    291: TeamIdentity("סבאח", "Azerbaijan", ("Sabah",)),
    292: TeamIdentity("קומו", "Italy", ("Como",)),
    293: TeamIdentity("ויקינג", "Norway", ("Viking",)),
    294: TeamIdentity("סלובן ברטיסלבה", "Slovakia", ("Slovan Bratislava", "S. Bratislava")),
    # Teams of earlier Sport5 seasons (2: 2023/24, 5: 2024/25, 8: 2025/26), added 2026-11-17.
    142: TeamIdentity("סביליה", "Spain", ("Sevilla",)),
    144: TeamIdentity("ריאל סוסיאדד", "Spain", ("Real Sociedad",)),
    146: TeamIdentity("ניוקאסל", "England", ("Newcastle", "Newcastle United")),
    150: TeamIdentity("הכוכב האדום", "Serbia", ("Crvena Zvezda", "Red Star Belgrade")),
    151: TeamIdentity("מילאן", "Italy", ("Milan", "AC Milan")),
    152: TeamIdentity("לאציו", "Italy", ("Lazio",)),
    154: TeamIdentity("בראגה", "Portugal", ("Braga", "SC Braga")),
    157: TeamIdentity("קופנהאגן", "Denmark", ("Copenhagen", "FC Copenhagen", "København")),
    160: TeamIdentity("בנפיקה", "Portugal", ("Benfica",)),
    161: TeamIdentity("סלטיק", "Scotland", ("Celtic",)),
    163: TeamIdentity("יאנג בויז", "Switzerland", ("Young Boys", "BSC Young Boys")),
    165: TeamIdentity("אנטוורפן", "Belgium", ("Antwerp", "Royal Antwerp")),
    169: TeamIdentity("זלצבורג", "Austria", ("Salzburg", "Red Bull Salzburg")),
    170: TeamIdentity("אוניון ברלין", "Germany", ("Union Berlin",)),
    201: TeamIdentity("יובנטוס", "Italy", ("Juventus",)),
    203: TeamIdentity("ספרטה פראג", "Czechia", ("Sparta Praha", "Sparta Prague")),
    205: TeamIdentity("מונאקו", "France", ("Monaco",)),
    207: TeamIdentity("לברקוזן", "Germany", ("Leverkusen", "Bayer Leverkusen")),
    208: TeamIdentity("אטאלנטה", "Italy", ("Atalanta",)),
    210: TeamIdentity("דינמו זאגרב", "Croatia", ("GNK Dinamo", "Dinamo Zagreb")),
    211: TeamIdentity("שטורם גראץ", "Austria", ("Sturm Graz",)),
    212: TeamIdentity("ברסט", "France", ("Brest", "Stade Brestois")),
    213: TeamIdentity("בולוניה", "Italy", ("Bologna",)),
    214: TeamIdentity("ג`ירונה", "Spain", ("Girona",)),
    215: TeamIdentity("סלובאן ברטיסלבה", "Slovakia", ("Slovan Bratislava", "S. Bratislava")),
    237: TeamIdentity("אתלטיק בילבאו", "Spain", ("Athletic Club", "Athletic Bilbao")),
    238: TeamIdentity("צ`לסי", "England", ("Chelsea",)),
    239: TeamIdentity("טוטנהאם", "England", ("Tottenham", "Tottenham Hotspur")),
    240: TeamIdentity("אייאקס", "Netherlands", ("Ajax",)),
    241: TeamIdentity("מארסיי", "France", ("Marseille", "Olympique de Marseille")),
    242: TeamIdentity("פרנקפורט", "Germany", ("Frankfurt", "Eintracht Frankfurt")),
    243: TeamIdentity("אולימפיאקוס", "Greece", ("Olympiacos",)),
    245: TeamIdentity("קרבאח", "Azerbaijan", ("Qarabağ", "Qarabag")),
    246: TeamIdentity("קייראט", "Kazakhstan", ("Kairat Almaty", "Kairat")),
    247: TeamIdentity("אוניון סן ז`ילואז", "Belgium", ("Union SG", "Union Saint-Gilloise")),
    249: TeamIdentity("פאפוס", "Cyprus", ("Pafos", "Pafos FC")),
}

# Sport5 ids that are explicitly the same club (Sport5 created a second team record for it).
# One UEFA club may be claimed by several Sport5 ids only through this list; anything else is ambiguous.
SPORT5_SAME_CLUB: dict[int, int] = {
    215: 294,  # Slovan Bratislava: id 215 in 2024/25 (name spelled סלובאן), id 294 in 2026/27
}
