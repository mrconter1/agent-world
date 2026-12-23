"""Names for people, in the order they are given out."""

NAMES = ["Anna", "Erik", "Maja", "Oskar", "Lina", "Hugo", "Sara", "Viktor", "Elsa", "Nils",
         "Ida", "Johan", "Freja", "Gustav", "Klara", "Axel", "Tove", "Björn", "Wilma", "Simon",
         "Dagny", "Ylva", "Pontus", "Zelda", "Urban",
         "Alva", "Birk", "Cornelia", "Didrik", "Ebba", "Folke", "Greta", "Harald", "Iris", "Jonas",
         "Kerstin", "Loke", "Märta", "Noel", "Olivia", "Per", "Rut", "Sixten", "Tilde", "Ulf",
         "Vera", "William", "Agnes", "Bertil", "Cecilia", "David", "Edith", "Fabian", "Gunilla", "Henrik",
         "Inga", "Jakob", "Karin", "Ludvig", "Moa", "Nora", "Otto", "Petra", "Ragnar", "Signe",
         "Ture", "Una", "Vide", "Astrid", "Bo",
         "Alma", "Arvid", "Beata", "Casper", "Disa", "Edvin", "Elin", "Emil", "Ester", "Felix",
         "Filippa", "Frans", "Gerda", "Gunnar", "Hanna", "Hedda", "Helge", "Hilda", "Ingrid", "Isak",
         "Ivar", "Jenny", "Josef", "Julia", "Kajsa", "Kalle", "Knut", "Lars", "Leo", "Linnea",
         "Lotta", "Lova", "Magnus", "Malin", "Matilda", "Melker", "Mikael", "Nanna", "Niklas", "Olle",
         "Ossian", "Patrik", "Pelle", "Pia", "Ramona", "Rune", "Rebecka", "Robin", "Rolf", "Ronja",
         "Runa", "Selma", "Sigrid", "Siv", "Sofia", "Staffan", "Sten", "Stina", "Svante", "Svea",
         "Sven", "Tage", "Tea", "Thea", "Tor", "Tora", "Tuva", "Tyra", "Ulla", "Valter",
         "Vendela", "Verner", "Viggo", "Vilgot", "Vilma", "Yngve", "Yrsa", "Åke", "Åsa", "Östen"]


def make_names(n):
    return [NAMES[i] if i < len(NAMES) else f"{NAMES[i % len(NAMES)]}{i // len(NAMES) + 1}"
            for i in range(n)]
