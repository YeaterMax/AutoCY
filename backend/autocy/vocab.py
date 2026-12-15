"""Vocabulary for turning free-text car posts (English, Greek, Russian) into fields."""

# Canonical make -> aliases (lowercase). The canonical name is also matched.
MAKES: dict[str, list[str]] = {
    "Alfa Romeo": ["alfa", "alfaromeo"],
    "Aston Martin": [],
    "Audi": ["ауди", "άουντι"],
    "Bentley": [],
    "BMW": ["бмв", "μπμβ", "bmv"],
    "BYD": [],
    "Cadillac": [],
    "Chevrolet": ["chevy", "шевроле"],
    "Chrysler": [],
    "Citroen": ["citroën", "ситроен"],
    "Cupra": [],
    "Dacia": [],
    "Daihatsu": [],
    "Dodge": [],
    "DS": [],
    "Ferrari": [],
    "Fiat": ["фиат"],
    "Ford": ["форд"],
    "Genesis": [],
    "Honda": ["хонда"],
    "Hyundai": ["hyndai", "hiwntai", "хендай", "хюндай"],
    "Infiniti": [],
    "Isuzu": [],
    "Jaguar": [],
    "Jeep": [],
    "Kia": ["киа"],
    "Lamborghini": [],
    "Land Rover": ["landrover", "range rover", "rangerover"],
    "Lexus": ["лексус"],
    "Maserati": [],
    "Mazda": ["мазда"],
    "McLaren": [],
    "Mercedes-Benz": ["mercedes", "merc", "benz", "мерседес", "μερσεντες"],
    "MG": [],
    "Mini": ["mini cooper"],
    "Mitsubishi": ["мицубиси"],
    "Nissan": ["ниссан"],
    "Opel": ["опель"],
    "Peugeot": ["пежо"],
    "Polestar": [],
    "Porsche": ["порше"],
    "Renault": ["рено"],
    "Rolls-Royce": ["rolls royce"],
    "Seat": [],
    "Skoda": ["škoda", "шкода"],
    "Smart": [],
    "SsangYong": ["ssang yong"],
    "Subaru": ["субару"],
    "Suzuki": ["сузуки"],
    "Tesla": ["тесла"],
    "Toyota": ["тойота", "τογιοτα"],
    "Volkswagen": ["vw", "volkswagon", "фольксваген"],
    "Volvo": ["вольво"],
}

# Common models per make, matched as whole words after the make (or alone for
# distinctive names). Lowercase; canonical spelling is title-cased on output
# unless listed in MODEL_DISPLAY.
MODELS: dict[str, list[str]] = {
    "Audi": ["a1", "a3", "a4", "a5", "a6", "a7", "a8", "q2", "q3", "q4", "q5", "q7", "q8", "tt", "e-tron", "rs3", "rs6", "s3"],
    "BMW": ["1 series", "2 series", "3 series", "4 series", "5 series", "7 series", "8 series", "x1", "x2", "x3", "x4", "x5", "x6", "x7", "i3", "i4", "ix", "z4", "m2", "m3", "m4", "m5", "116", "118", "120", "316", "318", "320", "520", "530"],
    "Citroen": ["c1", "c3", "c4", "c5", "berlingo"],
    "Dacia": ["sandero", "duster", "logan", "jogger"],
    "Fiat": ["500", "panda", "punto", "tipo", "doblo"],
    "Ford": ["fiesta", "focus", "kuga", "puma", "ranger", "mustang", "transit", "ecosport", "mondeo"],
    "Honda": ["fit", "jazz", "civic", "cr-v", "hr-v", "vezel", "insight", "accord", "freed", "shuttle", "n-box"],
    "Hyundai": ["i10", "i20", "i30", "tucson", "kona", "santa fe", "ix35", "elantra", "accent", "ioniq", "bayon"],
    "Kia": ["picanto", "rio", "ceed", "sportage", "stonic", "niro", "sorento", "soul", "ev6", "xceed"],
    "Land Rover": ["defender", "discovery", "evoque", "velar", "sport", "freelander"],
    "Lexus": ["is", "ct", "nx", "rx", "ux", "es", "gs", "lx"],
    "Mazda": ["2", "3", "6", "demio", "axela", "atenza", "cx-3", "cx-30", "cx-5", "cx-60", "mx-5", "bt-50"],
    "Mercedes-Benz": ["a-class", "b-class", "c-class", "e-class", "s-class", "cla", "cls", "gla", "glb", "glc", "gle", "gls", "g-class", "ml", "sl", "slk", "vito", "sprinter", "a180", "a200", "c180", "c200", "c220", "e200", "e220"],
    "Mini": ["cooper", "countryman", "clubman", "one"],
    "Mitsubishi": ["l200", "outlander", "asx", "pajero", "colt", "lancer", "space star"],
    "Nissan": ["note", "juke", "qashqai", "x-trail", "micra", "leaf", "navara", "march", "tiida", "dualis", "patrol"],
    "Opel": ["corsa", "astra", "insignia", "mokka", "crossland", "grandland", "zafira", "meriva"],
    "Peugeot": ["108", "208", "2008", "308", "3008", "508", "5008", "partner", "rifter"],
    "Porsche": ["911", "cayenne", "macan", "panamera", "taycan", "boxster", "cayman"],
    "Renault": ["clio", "captur", "megane", "kadjar", "twingo", "zoe", "arkana", "austral"],
    "Seat": ["ibiza", "leon", "arona", "ateca", "tarraco"],
    "Skoda": ["fabia", "octavia", "superb", "kodiaq", "karoq", "kamiq", "scala", "rapid"],
    "Subaru": ["impreza", "forester", "outback", "xv", "legacy", "levorg", "wrx", "brz"],
    "Suzuki": ["swift", "vitara", "jimny", "ignis", "baleno", "s-cross", "alto", "celerio", "sx4"],
    "Tesla": ["model 3", "model y", "model s", "model x"],
    "Toyota": ["yaris cross", "yaris", "corolla cross", "corolla", "auris", "aqua", "vitz", "prius", "c-hr", "chr", "rav4", "rav 4", "hilux", "land cruiser", "harrier", "camry", "avensis", "aygo", "passo", "sienta", "noah", "voxy", "alphard", "vellfire", "gr86", "supra", "fortuner", "probox"],
    "Volkswagen": ["golf", "polo", "passat", "tiguan", "t-roc", "t-cross", "touareg", "up", "id.3", "id.4", "caddy", "transporter", "amarok", "arteon", "jetta", "scirocco", "beetle", "taigo"],
    "Volvo": ["xc40", "xc60", "xc90", "v40", "v60", "s60", "s90", "ex30"],
    "BYD": ["atto 3", "dolphin", "seal", "sealion 7", "han"],
    "MG": ["zs", "hs", "mg4", "mg3", "marvel r"],
    "Daihatsu": ["mira", "move", "terios", "tanto", "copen"],
    "Jeep": ["wrangler", "renegade", "compass", "cherokee", "grand cherokee"],
    "Cupra": ["formentor", "born", "leon", "ateca"],
}

MODEL_DISPLAY = {
    "cr-v": "CR-V", "hr-v": "HR-V", "c-hr": "C-HR", "chr": "C-HR", "rav4": "RAV4", "rav 4": "RAV4",
    "cx-3": "CX-3", "cx-30": "CX-30", "cx-5": "CX-5", "cx-60": "CX-60", "mx-5": "MX-5", "bt-50": "BT-50",
    "x-trail": "X-Trail", "t-roc": "T-Roc", "t-cross": "T-Cross", "id.3": "ID.3", "id.4": "ID.4",
    "e-tron": "e-tron", "s-cross": "S-Cross", "n-box": "N-Box", "gr86": "GR86", "ev6": "EV6",
    "a-class": "A-Class", "b-class": "B-Class", "c-class": "C-Class", "e-class": "E-Class",
    "s-class": "S-Class", "g-class": "G-Class",
}

# District normalisation. Keys are lowercase fragments seen in posts/locations.
DISTRICTS: dict[str, list[str]] = {
    "Nicosia": ["nicosia", "lefkosia", "λευκωσία", "λευκωσια", "никосия", "strovolos", "στρόβολος", "στροβολος",
                "lakatamia", "λακατάμια", "latsia", "λατσιά", "aglantzia", "αγλαντζιά", "egkomi", "engomi", "έγκωμη",
                "dali", "δάλι", "geri", "γέρι", "tseri", "τσέρι", "kaimakli", "pallouriotissa", "anthoupoli",
                "tymvou", "τύμβου", "kokkinotrimithia", "akaki", "peristerona", "deftera", "pera chorio",
                "μέσα γειτονιά", "mesa geitonia"],
    "Limassol": ["limassol", "lemesos", "λεμεσός", "λεμεσος", "лимассол", "germasogeia", "γερμασόγεια", "agios athanasios",
                 "άγιος αθανάσιος", "mesa geitonia limassol", "kato polemidia", "κάτω πολεμίδια", "ypsonas", "ύψωνας",
                 "parekklisia", "pyrgos", "erimi", "kolossi", "episkopi", "moni", "zakaki", "agios tychonas"],
    "Larnaca": ["larnaca", "larnaka", "λάρνακα", "λαρνακα", "ларнака", "aradippou", "αραδίππου", "livadia", "λιβάδια",
                "oroklini", "ορόκλινη", "kiti", "κίτι", "dromolaxia", "δρομολαξιά", "pervolia", "athienou", "xylofagou",
                "pyla", "troulloi", "τρούλλοι", "kalokhorio", "kornos", "meneou", "tersefanou", "mazotos", "zygi", "ζύγι", "ζυγι"],
    "Paphos": ["paphos", "pafos", "πάφος", "παφος", "пафос", "geroskipou", "γεροσκήπου", "chloraka", "χλώρακα",
               "peyia", "pegeia", "πέγεια", "polis chrysochous", "emba", "empa", "kissonerga", "tala", "mesogi",
               "konia", "anavargos", "tremithousa", "kouklia", "coral bay"],
    "Famagusta": ["famagusta", "ammochostos", "αμμόχωστος", "αμμοχωστος", "фамагуста", "ayia napa", "agia napa",
                  "αγία νάπα", "αγια ναπα", "айя-напа", "айя напа", "paralimni", "παραλίμνι", "протарас", "protaras",
                  "πρωταράς", "deryneia", "δερύνεια", "sotira", "σωτήρα", "frenaros", "liopetri", "avgorou", "xylotymbou",
                  "kapparis"],
}

# Places in the north, which the user excluded.
NORTH = ["değirmenlik", "degirmenlik", "girne", "kyrenia", "κερύνεια", "lefkoşa", "gazimağusa", "gazimagusa",
         "güzelyurt", "guzelyurt", "morphou", "iskele", "lapta", "alsancak", "çatalköy", "catalkoy", "esentepe",
         "karpaz", "dikmen", "gönyeli", "gonyeli", "haspolat", "trnc", "kktc", "north cyprus", "northern cyprus",
         "akatu", "afanya", "pirhan", "kızılbaş", "kizilbas", "kızılbas", "mağusa", "magusa", "lefkosa", "tatlısu",
         "mehmetçik", "alayköy", "alaykoy", "yeniboğaziçi", "boğaz", "bogaz", "ozanköy", "karaoğlanoğlu", "zeytinlik"]

FUEL = {
    "Hybrid": ["hybrid", "υβριδικό", "υβριδικο", "υβριδ", "гибрид", "hev", "phev", "plug-in"],
    "Electric": ["electric", "ηλεκτρικό", "ηλεκτρικο", "электро", "электромоб", " ev ", "bev"],
    "Diesel": ["diesel", "ντίζελ", "ντιζελ", "πετρέλαιο", "πετρελαιο", "дизель", "tdi", "crdi", "dci", "d4d", "d-4d", "hdi", "cdti", "tdci", "bluehdi", "multijet"],
    "LPG": ["lpg", "υγραέριο", "газ"],
    "Petrol": ["petrol", "gasoline", "benzin", "βενζίνη", "βενζινη", "бензин", "tsi", "tfsi", "gti", "vvt-i", "vvti"],
}

GEARBOX = {
    "Automatic": ["automatic", "auto", "αυτόματο", "αυτοματο", "αυτόματο κιβώτιο", "автомат", "акпп", "dsg", "cvt", "tiptronic", "steptronic", "s tronic"],
    "Manual": ["manual", "χειροκίνητο", "χειροκινητο", "μηχανικό", "механика", "механ", "мкпп", "ручная"],
}

BODY = {
    "SUV": ["suv", "jeep", "τζιπ", "джип", "crossover", "κροσόβερ", "кроссовер"],
    "Hatchback": ["hatchback", "hatch", "χάτσμπακ", "хэтчбек"],
    "Sedan": ["sedan", "saloon", "σεντάν", "седан"],
    "Estate": ["estate", "wagon", "touring", "avant", "variant", "универсал", "station wagon"],
    "Coupe": ["coupe", "coupé", "κουπέ", "купе"],
    "Convertible": ["convertible", "cabrio", "cabriolet", "roadster", "spyder", "spider", "кабриолет"],
    "Pickup": ["pickup", "pick-up", "pick up", "αγροτικό", "αγροτικο", "пикап", "double cab", "double cabin"],
    "Minivan": ["minivan", "mpv", "μίνι βαν", "минивэн"],
    "Van": [" van ", "φορτηγάκι", "фургон", "panel van"],
}

COLOR = {
    "Black": ["black", "μαύρο", "μαυρο", "черный", "чёрный"],
    "White": ["white", "pearl white", "άσπρο", "ασπρο", "λευκό", "λευκο", "белый"],
    "Silver": ["silver", "ασημί", "ασημι", "серебр"],
    "Grey": ["grey", "gray", "γκρι", "серый", "graphite"],
    "Blue": ["blue", "μπλε", "синий", "голуб"],
    "Red": ["red", "κόκκινο", "κοκκινο", "красный"],
    "Green": ["green", "πράσινο", "πρασινο", "зелен"],
    "Brown": ["brown", "καφέ", "καφε", "коричнев"],
    "Beige": ["beige", "μπεζ", "бежев"],
    "Yellow": ["yellow", "κίτρινο", "κιτρινο", "желт"],
    "Orange": ["orange", "πορτοκαλί", "оранж"],
    "Gold": ["gold", "χρυσό", "золот"],
}

DRIVETRAIN = {
    "4WD/AWD": ["4x4", "4wd", "awd", "4matic", "xdrive", "quattro", "4motion", "all wheel", "τετρακίνητο", "τετρακινητο", "полный привод", "e-four"],
    "FWD": ["fwd", "front wheel", "προσθιοκίνητο", "передний привод"],
    "RWD": ["rwd", "rear wheel", "πισωκίνητο", "задний привод"],
}

# Posts containing these are not cars for sale.
NOT_FOR_SALE = ["for rent", "rent a car", "ενοικίαση", "ενοικιαση", "аренда", "прокат", "wanted", "looking for", "ζητείται",
                "ζητειται", "ψάχνω", "ψαχνω", "куплю", "ищу", "we buy", "αγοράζουμε", "αγοραζουμε", "lost", "found"]
PARTS = ["spare parts", "parts", "ανταλλακτικά", "ανταλλακτικα", "запчасти", "tyres", "tires", "λάστιχα", "ζάντες",
         "rims", "диски", "шины", "bicycle", "ποδήλατο", "велосипед", "atv", "scooter", "motocross", "motorbike",
         "μηχανάκι", "мотоцикл", "boat", "σκάφος", "jet ski", "trailer", "caravan", "chairs",
         "kymco", "vespa", "piaggio", "triumph", "ducati", "harley", "ktm", "kawasaki", "aprilia", "benelli", "cfmoto",
         "polaris", "can-am", "husqvarna", "buggy", "baggy", "quad", "γουρούνα"]


def search_name(make: str) -> str:
    """What people type in their posts: "Mercedes" rather than "Mercedes-Benz"."""
    if "-" in make:
        return next((a for a in MAKES.get(make, []) if a.isascii() and len(a) > 4), make).title()
    return make
