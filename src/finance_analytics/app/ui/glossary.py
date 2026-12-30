"""Plain-language explanations of every term that may not be obvious (Polish UI copy).

One source for all tooltips, so the same word is always explained the same way.
Use `G["twr"]` for `help=` of KPIs, section headings, filters and table columns.
"""

from __future__ import annotations

G: dict[str, str] = {
    # --- returns and risk -------------------------------------------------------------------
    "twr": (
        "TWR (stopa zwrotu ważona czasem) mówi, ile zarobiły same inwestycje, niezależnie od tego, kiedy i ile "
        "wpłacałeś. Tak podają swoje wyniki fundusze, więc można go porównać z rynkiem."
    ),
    "twr_annual": "TWR przeliczony na rok (średnio rocznie). Pokazywany tylko dla okresów od roku.",
    "xirr": (
        "XIRR (stopa ważona kapitałem) to Twój roczny zysk z uwzględnieniem dat i kwot wpłat i wypłat: "
        "oprocentowanie lokaty, która z tych samych wpłat dałaby Ci dziś tę samą kwotę. "
        "Pokazywany dla okresów od roku."
    ),
    "xirr_inception": (
        "Ile średnio rocznie zarabiają Twoje inwestycje (rachunki XTB i obligacje, bez kont bankowych) od pierwszej "
        "wpłaty do dziś, z uwzględnieniem dat i kwot wpłat i wypłat (XIRR): oprocentowanie lokaty, która z tych "
        "samych wpłat dałaby Ci dziś tę samą kwotę. Łatwo tę stopę porównać z inflacją albo lokatą. Jest liczona "
        "zawsze od początku, więc nie zależy od wybranego okresu; stopę za sam okres znajdziesz na stronie Zwroty. "
        "Pod spodem ta sama stopa realnie (po inflacji) albo, przy włączonym „Po inflacji”, nominalnie."
    ),
    "xirr_inception_none": "Na razie nie da się jej policzyć, np. przy historii krótszej niż dwa dni.",
    "drawdown": (
        "Spadek od szczytu: o ile procent portfel był poniżej swojego najwyższego wcześniejszego poziomu. Liczony na "
        "podstawie TWR, więc nowe wpłaty nie ukrywają spadków."
    ),
    "profit_ratio": (
        "Zysk całkowity jako procent wpłaconych pieniędzy: (wartość inwestycji − wpłaty) / wpłaty. Np. wpłaciłeś "
        "1000 zł, masz 1250 zł: +25%. Inwestycje to rachunki XTB i obligacje, bez kont bankowych: saldo w banku nie "
        "jest ani wpłatą, ani zyskiem. Pod spodem to samo po inflacji, z wpłatami w dzisiejszych złotych."
    ),
    "balance_edit": (
        "Tabela działa jak arkusz: zmieniasz konto, datę, kwotę albo notatkę w komórce, dodajesz wiersz na dole "
        "i usuwasz zaznaczony ikoną kosza. „Zapisz zmiany” sprawdza całą tabelę i nadpisuje plik "
        "cash_balances.csv; wycena i wpłaty przeliczają się od nowa. Kwoty wpisuj z kropką (12345.67)."
    ),
    "fx_result": (
        "Ile zarobiłeś (+) albo straciłeś (−) na samych kursach walut w wybranym okresie. Liczą się akcje, ETF-y i "
        "gotówka w USD, EUR i innych walutach na rachunkach inwestycyjnych, bez kont bankowych. Wynik każdego dnia "
        "to wartość w walucie razy zmiana kursu NBP; od zakupu do dziś daje to dokładnie różnicę między dzisiejszym "
        "kursem a kursem z dnia zakupu. Po sprzedaży zostaje część zrealizowana. Zmiany samych cen akcji się tu nie "
        "liczą."
    ),
    "fx_result_day": (
        "Ile zarobiłeś (+) albo straciłeś (−) dziś na samych kursach walut. Liczą się akcje, ETF-y i gotówka w USD, "
        "EUR i innych walutach na rachunkach inwestycyjnych, bez kont bankowych, wycenione po kursie rynkowym od "
        "początku dnia (od północy albo od zamknięcia sesji w USA) do teraz, tak jak na wykresie. Inne okresy "
        "korzystają z dziennych kursów NBP, ustalanych około południa; w 1D dałyby one wynik od wczorajszego "
        "południa. Zmiany samych cen akcji się tu nie liczą."
    ),
    "real_view": (
        "Pokazuje całą stronę w dzisiejszych złotych: każda wartość, wpłata i koszt są przeliczone wskaźnikiem cen "
        "GUS od swojego dnia do dziś. Wynik, TWR i zysk do wpłat są wtedy realne, czyli po odjęciu inflacji."
    ),
    "real_view_no_cpi": "Brak danych o inflacji (CPI z GUS): pobierz je na stronie Dane rynkowe.",
    "us_estimate": (
        "Wyłączone: ceny z giełd. Włączone: ETF-y kupione w Europie po zamknięciu swojej giełdy (zwykle 17:30) "
        "zmieniają się dalej tak jak ETF z USA na ten sam indeks, razem z kursem dolara, więc wieczorna sesja w USA "
        "liczy się od razu, a nie dopiero rano. Gdy giełda w Europie jest otwarta, liczy się prawdziwa cena. To "
        "szacunek: xStation pokazuje wartość bez niego. Dotyczy całej strony i ostatnich 40 dni. Wybór zostaje "
        "zapamiętany, także po ponownym uruchomieniu aplikacji."
    ),
    "us_estimate_on": (
        "Estymacja z USA jest włączona: ETF-y z Europy po zamknięciu swojej giełdy zmieniają się jak ich odpowiedniki "
        "w USA."
    ),
    "us_estimate_no_twins": (
        "Nie masz ETF-a z giełdy w Europie, dla którego aplikacja zna odpowiednik w USA (np. na S&P 500 albo MSCI "
        "World). Możesz wskazać go w pliku config/instruments.yaml, np. twin: VOO."
    ),
    "us_estimate_no_quotes_online": (
        "Brak notowań odpowiedników z USA. Pobierają się w tle; przełącznik włączy się po odświeżeniu strony."
    ),
    "us_estimate_no_quotes_offline": (
        "Brak notowań odpowiedników z USA: pobierz je przyciskiem „Pobierz brakujące dane” na stronie Dane rynkowe."
    ),
    "underwater": (
        "Jak głęboko portfel był pod kreską względem wpłaconych pieniędzy: najniższa wartość "
        "(wartość portfela − wpłaty) / wpłaty w wybranym okresie. Np. wpłaciłeś 1000 zł, najmniej miałeś 800 zł, "
        "dziś 1200 zł: tu −20%. Wartość dodatnia znaczy, że portfel nigdy nie był poniżej wpłat."
    ),
    "drawdown_current": "O ile procent portfel jest dziś poniżej swojego najwyższego poziomu w wybranym okresie.",
    "monthly_returns": "TWR całego portfela w każdym miesiącu kalendarzowym i w każdym roku.",
    "result_period": (
        "Zmiana wartości inwestycji w okresie po odjęciu wpłat i dodaniu wypłat, czyli to, co faktycznie zarobiłeś "
        "w złotych. Zawiera też wynik na walutach: gdy dolar drożeje, Twoje akcje w USD są warte więcej złotych, nawet "
        "jeśli ich cena stoi w miejscu. Ile dały same kursy, pokazuje kafelek „Wynik na walutach”. Procent obok to "
        "TWR. Inwestycje to rachunki XTB i obligacje, bez kont bankowych."
    ),
    "beat_market": (
        "Sprawdza, czy Twoje inwestycje dały więcej, niż gdybyś te same pieniądze w te same dni wkładał w indeks S&P "
        "500 (500 największych spółek z USA, z dywidendami). Konta bankowe się nie liczą.\n\n"
        "Nie ocenia walut: indeks jest kupiony dokładnie w tych walutach, w których masz inwestycje, więc kursy "
        "działają tak samo po obu stronach. Walutą funduszu jest ta, w której jest notowany. Ile dały same kursy, "
        "pokazuje kafelek „Wynik na walutach”, a wynik indeksu razem z kursem dolara strona „Co by było, gdyby…”."
    ),
    "beat_market_no_investments": (
        "Do porównania z S&P 500 liczą się tylko inwestycje (rachunki XTB i obligacje), a w wybranej części portfela "
        "są same konta bankowe."
    ),
    "beat_market_day": (
        "W 1D indeks jest bez dywidend, bo tylko taki ma notowania co 5 minut (z jednego dnia są pomijalne)."
    ),
    "beat_market_hours": (
        "W 1T i 1M indeks jest bez dywidend (z miesiąca to około 0,1%), bo tylko taki ma notowania co godzinę."
    ),
    "beat_market_quoted": (
        "Od ostatniego zamknięcia indeks idzie za bieżącymi notowaniami S&P 500 bez dywidend (z kilku dni są "
        "pomijalne)."
    ),
    "beat_market_missing": (
        "Brak notowań indeksu S&P 500 za ten okres. Pobierz dane rynkowe na stronie Dane rynkowe: indeks "
        "pobiera się razem z cenami Twoich instrumentów."
    ),
    "beat_market_waiting": (
        "Indeks S&P 500 nie ma jeszcze notowania zamknięcia w tym okresie (sesja w USA trwa albo jeszcze się nie "
        "zaczęła). Porównanie pojawi się po zamknięciu sesji i pobraniu danych rynkowych; dłuższy okres pokaże "
        "wynik do ostatniego notowania."
    ),
    "total_gain": "Wartość portfela minus wpłacony kapitał: łączny zysk od początku historii.",
    "today": (
        "Dzisiejszy zysk lub strata inwestycji (bez kont bankowych): zmiana ich wartości od zamknięcia poprzedniej "
        "sesji, bez wpłat i wypłat. Duża liczba to procent (TWR dnia), plakietka to kwota w złotych. W rozbiciu "
        "powyżej „Bez walut” to wynik bez zmiany kursów walut; akcje, ETF-y i metale są liczone w walucie "
        "instrumentu po wczorajszym kursie NBP, a „Waluty” to sama zmiana kursu na pozycjach i gotówce w walutach "
        "obcych. W weekend, w święto i zanim pobierzesz dzisiejsze notowania, widać ostatnią sesję."
    ),
    "position_today": (
        "Dzisiejszy wynik pozycji: zmiana kursu instrumentu w jego walucie od zamknięcia poprzedniej sesji, bez "
        "zmiany kursu walut. Ten sam dzień co w kafelku Dzisiaj, który liczy cały portfel w złotych. Zakup lub "
        "sprzedaż w ciągu dnia nie zmienia wyniku. Kreska oznacza, że pozycji nie było przy poprzednim zamknięciu."
    ),
    "pnl_pct_local": (
        "O ile urósł lub spadł instrument od zakupu, w jego walucie, bez zmiany kursu walut: wartość w walucie "
        "instrumentu w porównaniu z kosztem przeliczonym po kursie NBP z dnia zakupu. Wynik w złotych obok "
        "uwzględnia też waluty, więc procent i kwota mogą mieć różne znaki."
    ),
    "contributed": (
        "Suma wpłat minus wypłaty na inwestycje, przeliczona na PLN po kursie NBP z dnia operacji: wpłaty i wypłaty "
        "z rachunków XTB oraz zakupy obligacji minus wypłacone kupony i wykupy. Salda kont bankowych się nie liczą: "
        "pensja i wydatki to nie zmiana inwestycji. Przelew z XTB do banku jest wypłatą."
    ),
    "portfolio_value": "Wartość wszystkich pozycji i gotówki na wszystkich rachunkach, w PLN.",
    # --- stocks vs currency -----------------------------------------------------------------
    "attribution": (
        "Rozbicie wyniku w PLN: (1 + wynik) = (1 + ceny) × (1 + waluty) × (1 + pozostałe). Mnożymy, a nie "
        "dodajemy, bo stopy zwrotu się składają."
    ),
    "part_price": "Wynik ze zmiany cen akcji i ETF w ich własnej walucie (np. w USD), przy stałym kursie walut.",
    "part_fx": (
        "Wynik ze zmiany kursu złotego wobec walut, w których notowane są Twoje instrumenty i w których "
        "trzymasz gotówkę."
    ),
    "part_other": (
        "Wszystko poza cenami i walutami: dywidendy, odsetki od wolnych środków, podatki, opłaty oraz różnica "
        "między ceną zakupu a ceną zamknięcia w dniu zakupu."
    ),
    "fx_sign": (
        "Wynik z kursu zależy od tego, ile w danej walucie miałeś, gdy kurs się zmieniał. Może więc mieć inny "
        "znak niż zmiana kursu w całym okresie, np. gdy dokupowałeś przy niskim kursie, a potem kurs wzrósł."
    ),
    # --- positions and valuation -------------------------------------------------------------
    "ticker": "Skrót instrumentu na giełdzie. Sufiks oznacza giełdę: .US to USA, .UK to Londyn.",
    "cost": "Ile zapłaciłeś za pozycje, które nadal masz, w PLN po kursie NBP z dnia zakupu.",
    "pnl": "Wartość dziś minus koszt zakupu (zysk lub strata niezrealizowana, przed podatkiem).",
    "share": "Jaką część wartości całego portfela stanowi ta pozycja.",
    "last_price": "Ostatnia cena zamknięcia w walucie instrumentu; w trybie online cena z ostatniego odświeżenia.",
    "trend_90": "Wynik pozycji (wartość minus koszt) w PLN w ostatnich 90 dniach. Dokupienie akcji nie wygina linii.",
    "allocation": "Podział dzisiejszej wartości portfela według wybranej kategorii.",
    "composition": (
        "Słupek pokazuje wartość każdej części portfela na koniec dnia, tygodnia lub miesiąca (w 1D: każdej "
        "godziny). Widać, jak zmieniał się skład portfela w wybranym okresie."
    ),
    "asset_class": (
        "Rodzaj aktywa: akcje, ETF (fundusz notowany na giełdzie), metale szlachetne, obligacje, gotówka, krypto. "
        "Metale szlachetne to ETC, ETN i ETF z nazwą kruszcu (złoto, srebro, platyna, pallad); fundusze "
        "spółek wydobywczych zostają w ETF. Krypto to ETC, ETN i ETF na bitcoina, ethereum i inne kryptowaluty; "
        "fundusze spółek z branży (górnicy, blockchain) zostają w ETF. Inne to pozostałe ETC i ETN, np. na ropę. "
        "Klasę pojedynczego tickera zmienisz w pliku config/instruments.yaml w katalogu danych."
    ),
    "etf": "ETF to fundusz notowany na giełdzie, zwykle odwzorowujący indeks (np. S&P 500, MSCI World).",
    "cash": "Wolne środki na rachunku maklerskim, w walucie rachunku.",
    # --- periods ------------------------------------------------------------------------------
    "periods": (
        "1D: dzień z kafelka „Dzisiaj”, co 5 minut. 1T: ostatni tydzień (7 dni). 1M: ostatni miesiąc. "
        "3M: trzy miesiące. YTD: od początku bieżącego roku. 1R: ostatni rok. 3L: trzy lata. Maks.: cała historia."
    ),
    "breakdown": "Według czego podzielić portfel: klasy aktywów, rachunki, instrumenty albo waluty.",
    "period_remembered": "Portfel otwiera się na ostatnio wybranym okresie, także po ponownym uruchomieniu aplikacji.",
    "main_measure": (
        "Wynik: zysk lub strata inwestycji od początku okresu, bez wpłat i wypłat, czyli jak pracowały Twoje pieniądze."
        " Wartość: ile portfel był wart, razem z wpłatami i kontami bankowymi, czyli jak rósł Twój majątek. Po "
        "najechaniu na wykres obok kwoty widać zwrot w procentach (TWR) od początku okresu."
    ),
    "intraday": (
        "Wartość portfela w ciągu dnia z kafelka „Dzisiaj”, co 5 minut, razem z pre-market i post-market w USA. "
        "Każda pozycja zmienia się z ceną instrumentu i kursem waluty, a ostatni punkt to dzisiejsza wycena. Przed "
        "otwarciem giełdy jej instrumenty mają cenę z poprzedniego zamknięcia. Przerywana linia to wartość na "
        "zamknięciu, od którego liczy się dzisiejszy wynik. O północy akcje z USA wracają do ceny z zamknięcia "
        "sesji: post-market po północy (do 2:00) nie liczy się do nowego dnia. Przez cały dzień przyjmowany jest skład "
        "portfela z końca dnia."
    ),
    "hourly": (
        "W 1T i 1M wykres pokazuje wartość portfela co godzinę, razem z pre-market i post-market w USA, bez "
        "weekendów. Każda pozycja zmienia się z ceną instrumentu i rynkowym kursem waluty; dla każdego dnia "
        "przyjmowany jest skład portfela z jego końca. Wycena dzienna korzysta z cen zamknięcia i kursów NBP, a "
        "godzinowa z cen i kursów rynkowych, dlatego na początku okresu różnią się o dziesiąte części procenta. "
        "Wykres rozkłada tę różnicę równo na cały okres: zaczyna się od zamknięcia z początku okresu i kończy na "
        "dzisiejszej wycenie."
    ),
    "hourly_fetch": (
        "Pobiera z Yahoo godzinowe notowania posiadanych instrumentów, kursów walut i S&P 500 z ostatnich 40 dni "
        "oraz 5-minutowe z ostatnich 5 dni. Wysyła tylko tickery. To jednorazowe pobranie: w trybie offline "
        "aplikacja sama nic nie pobiera."
    ),
    "intraday_fetch": (
        "Pobiera z Yahoo 5-minutowe notowania posiadanych instrumentów i kursy walut z ostatnich 5 dni. Wysyła tylko "
        "tickery. To jednorazowe pobranie: w trybie offline aplikacja sama nic nie pobiera."
    ),
    # --- currencies and market data -------------------------------------------------------------
    "nbp_rate": (
        "Kurs średni NBP (tabela A), publikowany w dni robocze ok. 12:00. Stosowany do wyceny historii, kosztów "
        "i rozliczeń podatkowych."
    ),
    "fx_change": "Zmiana średniego kursu NBP tej waluty w czasie, gdy instrument był w portfelu.",
    "price_change": "Zmiana ceny instrumentu w jego walucie w czasie, gdy był w portfelu.",
    "quotes": "Liczba dni z zapisanym notowaniem w lokalnej bazie.",
    "split": (
        "Split to podział akcji (np. 1 akcja na 10 tańszych). Ceny z Yahoo są wtedy korygowane wstecz, "
        "więc aplikacja przelicza też liczbę akcji."
    ),
    "yahoo_ticker": "Ticker w Yahoo Finance, z którego pobierane są ceny. Powstaje z tickera XTB.",
    "last_error": "Ostatni błąd przy pobieraniu danych; puste pole oznacza, że ostatnie pobranie się udało.",
    # --- accounts and imports -------------------------------------------------------------------
    "ike": "IKE (Indywidualne Konto Emerytalne): zyski zwolnione z podatku Belki przy wypłacie po 60. roku życia.",
    "ikze": (
        "IKZE (Indywidualne Konto Zabezpieczenia Emerytalnego): wpłaty odliczasz od podstawy podatku, a wypłata "
        "po 65. roku życia jest opodatkowana ryczałtem 10%."
    ),
    "account_kind": "Zwykły rachunek maklerski albo rachunek z ulgą podatkową (IKE, IKZE).",
    "account_cash": "Saldo gotówki: suma wszystkich operacji gotówkowych w walucie rachunku.",
    "wht": (
        "Podatek u źródła (WHT) pobierany przez kraj spółki od dywidendy, np. 15% w USA przy złożonym "
        "formularzu W-8BEN."
    ),
    "position": "Pojedynczy zakup instrumentu. Kilka zakupów tej samej spółki to kilka pozycji.",
    # --- dividends ----------------------------------------------------------------------------
    "dividend_gross": "Dywidenda przed jakimkolwiek podatkiem: tyle spółka wypłaciła na Twoje akcje.",
    "dividend_net": "Dywidenda, która faktycznie wpłynęła na rachunek, po potrąceniu podatku u źródła.",
    "dividend_rate": (
        "Kurs NBP z ostatniego dnia roboczego przed dniem wypłaty (tzw. D-1). Tak przelicza się dywidendy "
        "w zeznaniu podatkowym. Rachunek w PLN dostaje już złotówki, więc tam kurs wynosi 1."
    ),
    "tax_due": (
        "Szacunek podatku do dopłaty w Polsce (zeznanie PIT-38): 19% dywidendy brutto minus podatek "
        "pobrany za granicą, nie mniej niż zero. Na IKE i IKZE nie płacisz go wcale. To szacunek, nie porada "
        "podatkowa."
    ),
    "wht_rate": "Jaka część dywidendy brutto została pobrana jako podatek u źródła.",
    "dividend_yield": (
        "Dywidendy netto z ostatnich 12 miesięcy w relacji do dzisiejszej wartości portfela: ile procent "
        "rocznie dostajesz w gotówce."
    ),
    "dividend_payments": "Liczba wypłat dywidendy (jedna wypłata na rachunek i dzień).",
    # --- inflation ------------------------------------------------------------------------------
    "cpi": (
        "CPI to wskaźnik cen towarów i usług konsumpcyjnych, który co miesiąc publikuje GUS. Pokazuje, o ile "
        "wzrosły ceny koszyka zakupów przeciętnego gospodarstwa domowego."
    ),
    "inflation": (
        "Inflacja w okresie: o ile procent wzrosły ceny między początkiem a końcem okresu (z indeksu CPI GUS). Tyle "
        "musi zarobić portfel, żeby jego siła nabywcza się nie zmniejszyła."
    ),
    "real_return": (
        "Zwrot realny to zwrot nominalny po odjęciu inflacji: (1 + zwrot nominalny) / (1 + inflacja) − 1. Mówi, o "
        "ile więcej możesz dziś kupić za zainwestowaną złotówkę niż na początku okresu."
    ),
    "todays_pln": (
        "Wartości z przeszłości przeliczone na dzisiejszą siłę nabywczą złotego: wartość × poziom cen dziś / "
        "poziom cen wtedy. Dzięki temu widać, czy portfel rósł realnie, a nie tylko nominalnie."
    ),
    "cpi_estimated": (
        "GUS publikuje inflację za dany miesiąc w połowie następnego. Dla nowszych miesięcy aplikacja przyjmuje "
        "ostatnią opublikowaną inflację rok do roku, rozłożoną równo na miesiące, więc wynik realny jest wtedy "
        "przybliżony."
    ),
    "real_profit": (
        "Zysk realny, czyli „na czysto” po inflacji: wartość portfela dziś minus wpłaty i plus wypłaty, każda "
        "przeliczona na dzisiejsze złote według CPI z GUS. Przykład: 10 000 zł wpłacone, gdy ceny były o 8% niższe, "
        "to dziś 10 800 zł; przy wartości 11 500 zł zysk nominalny wynosi 1 500 zł, a realny 700 zł. Procent liczy "
        "się od wpłat w dzisiejszych złotych."
    ),
    "real_xirr": (
        "XIRR liczony na kwotach przeliczonych na dzisiejsze złote: roczny zysk ponad inflację, z uwzględnieniem "
        "dat i kwot wpłat i wypłat. Pokazywany dla okresów od roku."
    ),
    "twr_real": "TWR w wybranym okresie po odjęciu inflacji z tego samego okresu: (1 + TWR) / (1 + inflacja) − 1.",
    "bond_real": (
        "Ile ten zakup zarobił ponad inflację od dnia zakupu: (wartość brutto dziś + wypłacone kupony) / wpłata, "
        "wszystko w dzisiejszych złotych według CPI z GUS, minus 1. Przed podatkiem i opłatą za wcześniejszy "
        "wykup. Wynik dodatni oznacza, że obligacja pobiła inflację."
    ),
    # --- treasury bonds -------------------------------------------------------------------------
    "bond_series": (
        "Seria to skrót obligacji: typ, miesiąc i rok wykupu. EDO0736 to obligacja 10-letnia kupiona "
        "w lipcu 2026 r., wykupywana w lipcu 2036 r."
    ),
    "bond_types": (
        "OTS: 3 miesiące, oprocentowanie stałe. ROR: rok, DOR: 2 lata, oprocentowanie według stopy NBP, odsetki co "
        "miesiąc. TOS: 3 lata, oprocentowanie stałe. COI: 4 lata, inflacja + marża, odsetki co rok. EDO: 10 lat, "
        "ROS: 6 lat, ROD: 12 lat, inflacja + marża, odsetki dopisywane do kapitału."
    ),
    "bond_edo": (
        "EDO to 10-letnie obligacje emerytalne. Od drugiego roku dają inflację plus marżę, a odsetki co roku "
        "dopisują się do kapitału, więc dostajesz je dopiero przy wykupie."
    ),
    "bond_coi": (
        "COI to 4-letnie obligacje indeksowane inflacją. Od drugiego roku dają inflację plus marżę, a odsetki "
        "są wypłacane co roku na Twoje konto."
    ),
    "bond_margin": (
        "Marża to stała nadwyżka ponad inflację (EDO, COI, ROS, ROD) albo ponad stopę referencyjną NBP "
        "(ROR, DOR), ustalona w dniu zakupu na cały czas trwania obligacji."
    ),
    "bond_current_rate": (
        "Oprocentowanie w bieżącym okresie odsetkowym, w skali roku. W pierwszym okresie jest stałe, potem "
        "zależy od inflacji albo stopy NBP."
    ),
    "bond_avg_rate": "Bieżące oprocentowanie wszystkich obligacji, średnio ważone ich wartością brutto.",
    "bond_rate_source": (
        "Oficjalna: ogłoszona przez Ministerstwo Finansów. Wyliczona: policzona przez aplikację z inflacji GUS lub "
        "stopy NBP, dopóki oficjalna nie trafi do pliku ze stopami. Tylko marża: brakuje jeszcze danych o inflacji, "
        "więc odsetki mogą być zaniżone."
    ),
    "bond_period": (
        "Okres odsetkowy to rok (miesiąc w ROR i DOR) liczony od dnia zakupu. Na jego końcu odsetki są "
        "wypłacane albo dopisywane do kapitału, a oprocentowanie może się zmienić."
    ),
    "bond_accrued": (
        "Odsetki naliczone do dziś przed podatkiem: w EDO, ROS, ROD i TOS razem z dopisanymi wcześniej, "
        "w COI, ROR i DOR tylko z bieżącego okresu, bo wcześniejsze już wypłacono."
    ),
    "bond_capitalization": (
        "Kapitalizacja: po każdym roku odsetki dopisują się do wartości obligacji i w kolejnym roku też "
        "zarabiają. Tak działają EDO, ROS, ROD i TOS."
    ),
    "bond_gross": "Wartość nominalna 100 zł za sztukę plus naliczone odsetki, przed podatkiem i opłatą za wykup.",
    "bond_early_fee": (
        "Opłata za wcześniejszy wykup, w złotych za sztukę. W EDO, ROS, ROD i TOS nigdy nie jest wyższa niż "
        "naliczone odsetki; w COI, ROR i DOR tak jest tylko w pierwszym okresie. OTS zwraca wtedy 100 zł bez "
        "odsetek."
    ),
    "bond_payout": (
        "Ile dostałbyś, gdybyś dziś zlecił wcześniejszy wykup: wartość minus opłata i 19% podatku od odsetek "
        "(na IKE bez podatku). Szacunek: bank liczy odsetki jeszcze za kilka dni roboczych po zleceniu."
    ),
    "bond_maturity": "Dzień wykupu: wtedy dostajesz 100 zł za sztukę i pozostałe odsetki.",
    "bond_account": (
        "Rachunek obligacji z pliku accounts.yaml. Pierwszy powstaje sam; dla obligacji na IKE ustaw tam "
        "tax_wrapper: IKE, a aplikacja nie będzie liczyć podatku."
    ),
    "bond_purchase": "Dzień, w którym obligacje zostały zapisane w Twoim rejestrze; od niego liczą się odsetki.",
    "bond_quantity": "Liczba obligacji. Jedna sztuka ma wartość nominalną 100 zł.",
    "bond_flows": (
        "Zakup obligacji to wpłata do portfela, a wypłacone odsetki i wykup to wypłaty z niego, bo trafiają "
        "na konto w banku. Odsetki widać więc w zwrotach w części „pozostałe”."
    ),
    # --- cash at banks --------------------------------------------------------------------------
    "bank_account": (
        "Konto bankowe to konto, na którym trzymasz gotówkę (np. osobiste, oszczędnościowe, walutowe). "
        "Aplikacja nie łączy się z bankiem: saldo wpisujesz sam."
    ),
    "balance": "Saldo to kwota na koncie w jego walucie, w dniu, który wpisałeś. Obowiązuje do kolejnego wpisu.",
    "balance_snapshot": (
        "Dzień, na który zapisujesz saldo konta. Aplikacja zakłada, że saldo nie zmienia się do kolejnego wpisu, a "
        "przed pierwszym konto jeszcze nie istnieje. Im częściej wpisujesz salda, tym dokładniejszy wykres."
    ),
    "balance_date": (
        "Dzień ostatniego zapisanego salda. Starsze niż 30 dni oznaczamy, bo wartość może już nie być aktualna."
    ),
    "balance_stale": (
        "„Nieaktualne” oznacza, że ostatnie saldo jest starsze niż 30 dni. Dopisz nowe, żeby gotówka w portfelu była "
        "aktualna."
    ),
    "cash_total": "Suma sald wszystkich kont bankowych przeliczonych na PLN po ostatnim kursie NBP.",
    "cash_flows": (
        "Każda zmiana salda między zapisami (wypłata, przelew, odsetki) jest liczona jako wpłata do portfela "
        "albo wypłata z niego. Dzięki temu gotówka nie pokazuje zwrotu, a odsetki z konta oszczędnościowego "
        "nie wchodzą do wyniku. Zmienia się tylko wartość sald w obcych walutach, przez kurs."
    ),
    "csv_export": (
        "Pliki CSV to Twoje dane w prostym formacie, który otworzysz w Excelu. Pobranie zapisuje plik tylko "
        "na tym komputerze. Pusty szablon pokazuje, jak wypełnić plik."
    ),
    "csv_import": (
        "Wgrany plik jest najpierw sprawdzany i pokazany. Poprawne wiersze są dopisywane na koniec Twojego "
        "pliku; nic nie jest nadpisywane, a wiersze z błędami są pomijane."
    ),
    "import_folder": (
        "Wskaż cały folder, który zapisał xStation (także z podfolderami kont). Aplikacja weźmie z niego pliki "
        ".xlsx i .zip, pominie resztę i skopiuje eksporty do własnego katalogu danych. Folder źródłowy zostaje "
        "nietknięty."
    ),
    "import_files": (
        "Plik .zip dokładnie taki, jaki zapisuje xStation, albo wybrane pliki .xlsx. Zip jest rozpakowywany "
        "w pamięci; nic nie trafia poza ten komputer."
    ),
    # --- inbox ----------------------------------------------------------------------------------
    "inbox": (
        "Folder, do którego zapisujesz eksporty z xStation. Aplikacja sprawdza go co minutę i kopiuje nowe pliki "
        "do własnego katalogu danych, więc nie musisz ich importować ręcznie. Działa bez internetu."
    ),
    # --- reset ----------------------------------------------------------------------------------
    "reset": (
        "Usuwa wybrane pliki z katalogu danych aplikacji i czyści z bazy wszystko, co z nich pochodziło. "
        "Ustawienia i folder skrzynki zostają nietknięte. Zanim usuniesz, pobierz kopię zapasową."
    ),
    "market_cache": (
        "Ceny, kursy walut i inflacja zapisane lokalnie. To dane publiczne: po usunięciu można je pobrać "
        "ponownie na stronie Dane rynkowe."
    ),
    # --- network --------------------------------------------------------------------------------
    "offline": (
        "Aplikacja sama nie łączy się z internetem i liczy wszystko na podstawie zapisanych danych. Dane rynkowe "
        "pobierasz tylko wtedy, gdy klikniesz przycisk na stronie Dane rynkowe."
    ),
    "online": (
        "Aplikacja odświeża ceny i kursy. Wysyła wyłącznie tickery, kody walut i daty, nigdy kwoty, ilości "
        "ani numery rachunków."
    ),
    "live_status": (
        "Stan cen na żywo. Pulsująca zielona lampka: strumień działa i ceny przychodzą same. Pełna zielona: ceny "
        "pobierane co ustawiony czas; obok godzina ostatnich cen. Pusta bursztynowa: trwa łączenie. Czerwona: błąd, "
        "aplikacja ponawia próbę. Pusta szara: giełdy i rynek walut są zamknięte."
    ),
    "live_source": (
        "Odpytywanie: aplikacja co ustawiony czas pyta Yahoo o ostatnią cenę każdego instrumentu. Strumień: jedno "
        "stałe połączenie, przez które Yahoo samo przysyła każdą nową cenę, gdy giełda działa. W obu trybach "
        "liczą się też ceny z pre-market i post-market w USA, a wysyłane są tylko tickery."
    ),
    "live_refresh": (
        "Odpytywanie: co ile pobierać ceny, od 2 minut do godziny; przy krótszym odstępie Yahoo mogłoby odrzucać "
        "zapytania. Gdy żadna giełda nie działa, a handel trwa tylko na rynku walut, nie częściej niż co 5 minut. "
        "Strumień: ceny przychodzą same, a to ustawienie mówi, co ile (od 1 do 60 sekund) odświeżać kafelki, wykres "
        "wartości i pozycje na stronie Portfel. Przy odświeżaniu co 1–2 sekundy strona zużywa wyraźnie więcej "
        "procesora niż co 5."
    ),
    "resources": (
        "Ile mocy komputera zużywa sama aplikacja (jej serwer na tym komputerze), mierzone co 5 sekund. Nie obejmuje "
        "karty przeglądarki. Obciążenie całego komputera, razem z innymi programami, pokazuje tylko kafelek "
        "„Procesor: komputer”. Zielony: zużycie w normie, bursztynowy: podwyższone, czerwony: wysokie (warto wtedy "
        "zmienić ustawienia cen na żywo). Pierwsza minuta po starcie nie jest mierzona, bo uruchamianie zawsze mocno "
        "obciąża komputer. Pomiar zostaje na tym komputerze."
    ),
    "resources_cpu": (
        "Tylko ta aplikacja, bez innych programów. Procent jednego rdzenia procesora: aplikacja liczy głównie na "
        "jednym rdzeniu, więc 100% oznacza, że w pełni go zajmuje. Jej udział w całym procesorze jest w kafelku obok. "
        "Średnia z ostatniej minuty, więc obejmuje też stronę, z której właśnie przyszedłeś, np. Portfel odświeżany co "
        "kilka sekund. Bursztynowy od 25%, czerwony od 50%."
    ),
    "resources_machine": (
        "Obciążenie całego komputera przez wszystkie programy: 100% oznacza, że zajęte są wszystkie rdzenie. Pod "
        "spodem podział na tę aplikację i całą resztę, w tej samej skali. Gdy aplikacja działa wolno, a większość "
        "zajmują inne programy, przyczyna leży poza nią. Średnia z ostatniej minuty. Bursztynowy od 60%, czerwony od "
        "85%."
    ),
    "resources_memory": (
        "Pamięć RAM zajęta przez aplikację i jej udział w całej pamięci komputera. Bursztynowy od 600 MB, "
        "czerwony od 1,2 GB."
    ),
    "resources_feed": (
        "Część rdzenia zużywana przez wątek cen na żywo (odpytywanie albo strumień), średnio z ostatniej "
        "minuty. Przerysowywanie stron liczy się osobno, w kafelku „Procesor: aplikacja”."
    ),
    "today_tile": (
        "Od północy: nowy dzień zaczyna się o 0:00. Według sesji giełdy w USA: nowy dzień zaczyna się przy otwarciu "
        "sesji (zwykle 15:30), a po zamknięciu wynik zostaje do następnego otwarcia; ruchy walut i innych giełd "
        "między sesjami wliczają się do następnej. Działa, gdy masz instrumenty z USA."
    ),
    "today_us_session": (
        " Dzień liczony według sesji giełdy w USA: zaczyna się przy otwarciu, a po zamknięciu wynik zostaje do "
        "następnego otwarcia. Zmienisz to w Ustawieniach."
    ),
    "today_calendar_day": " Dzień liczony od północy. Zmienisz to w Ustawieniach.",
    "markets": (
        "Lampka pokazuje stan giełdy: pełna zielona – otwarta, pusta – zamknięta, lewa połówka – pre-market, "
        "prawa połówka – post-market. Obok czas do otwarcia, a gdy giełda jest otwarta, do zamknięcia zwykłej "
        "sesji. Sesje w czasie polskim: USA 15:30–22:00 "
        "(pre-market od 10:00, post-market do 2:00), Londyn i Niemcy (Xetra) 9:00–17:30, Warszawa (GPW) "
        "9:00–17:00; przez kilka tygodni wiosną i jesienią USA o godzinę wcześniej. Uwzględnia święta i skrócone "
        "sesje; liczone na tym komputerze, bez internetu."
    ),
    "portfolio_filter": (
        "Pokazuje na tej stronie tylko wybraną część portfela: klasy aktywów lub instrumenty. W jednym polu "
        "wystarczy, że pozycja pasuje do którejkolwiek z wybranych opcji; gdy wypełnisz oba pola, musi pasować do "
        "obu. Wycinek liczony jest jak osobny portfel: kupno instrumentu to wpłata do wycinka, sprzedaż i dywidenda "
        "to wypłata, więc TWR, XIRR i wynik pokazują, ile zarobiły same wybrane pozycje. Filtr trwa, dopóki nie "
        "zamkniesz karty przeglądarki. Pozostałe strony zawsze pokazują cały portfel; części portfela obok siebie "
        "zobaczysz na stronie Porównanie."
    ),
    "sp500_reference": (
        "Dodaje do wykresu linię S&P 500 z kafelka „Czy pobiłeś giełdę?”: te same wpłaty i wypłaty w te same "
        "dni, ale w indeksie S&P 500 (z dywidendami), kupionym w tych samych walutach co Twoje inwestycje; na "
        "kontach bankowych ma ona takie same salda jak Ty. Na wykresie wyniku obie linie startują od zera, na wykresie "
        "wartości od wartości portfela na początku okresu."
    ),
    "compare_series": (
        "Do 8 linii naraz: cały portfel, klasy aktywów, pojedyncze instrumenty (łącznie ze wszystkich rachunków) i "
        "S&P 500. Każda część liczona jest jak osobny portfel: kupno to wpłata do niej, sprzedaż i dywidenda to "
        "wypłata, więc linia pokazuje tylko ruch rynku na tym, co faktycznie miałeś. Filtr ze strony Portfel tu nie "
        "działa. Wybór trwa, dopóki nie zamkniesz karty przeglądarki."
    ),
    "compare_unit": (
        "TWR: skumulowany zwrot każdej linii od początku okresu, niezależny od wpłat i wypłat, więc części różnej "
        "wielkości dają się porównać. Wartość w zł: ile była warta każda część danego dnia; S&P 500 nie ma tu "
        "wartości, więc znika z wykresu."
    ),
    "compare_gaps": (
        "Linia obejmuje tylko dni, w których coś z tej części miałeś (i dzień przed zakupem, od którego liczy się "
        "start). Po sprzedaży wszystkiego się urywa, a po ponownym zakupie wraca na ten sam poziom: gdy nic nie "
        "masz, zwrot się nie zmienia."
    ),
    "compare_result": (
        "Wartość na koniec okresu minus wartość na początku, minus wpłaty do tej części (zakupy) i plus wypłaty z "
        "niej (sprzedaże, dywidendy), czyli ile ta część zarobiła w złotych."
    ),
    # --- "Co by było, gdyby…" (R-018, D-098 to D-101, D-104) ---------------------------------------------------
    "whatif_scope": (
        "Wszystkie odpowiedzi na tej stronie dotyczą Twoich inwestycji: rachunków XTB z ich gotówką i obligacji, bez "
        "kont bankowych. Zmiana salda w banku to dla aplikacji wpłata albo wypłata, więc nie da się z niej policzyć "
        "zysku."
    ),
    "whatif_periods": (
        "1M: ostatni miesiąc. 3M: trzy miesiące. YTD: od początku roku. 1R: ostatni rok. 3L: trzy lata. Maks.: od "
        "pierwszej wpłaty. W krótszym okresie każda alternatywa zaczyna od wartości Twoich inwestycji z pierwszego "
        "dnia okresu, a okres wybiera też sprzedaże i zakupy w sekcji „Moje decyzje”."
    ),
    "whatif_taxes": (
        "Rzeczywistość: wycena taka jak w całej aplikacji, czyli po podatku pobranym u źródła (odsetki, dywidendy, "
        "obligacje), bez podatku od zysków. Na rękę: kwota, która zostałaby po sprzedaży wszystkiego dziś. "
        "Odejmujemy wtedy 19% od zysku na zwykłych rachunkach (zyski i straty razem, jak w jednym PIT-38), 10% od "
        "całości IKZE oraz opłatę i podatek za wcześniejszy wykup obligacji; IKE jest bez podatku, a złoto bez "
        "podatku po pół roku od końca miesiąca zakupu. Dotyczy sekcji „Gdybym zrobił inaczej” i karty IKE/IKZE. To "
        "szacunek, nie porada podatkowa."
    ),
    "whatif_shadow": (
        "Każda linia to te same pieniądze w innej inwestycji: pierwszego dnia okresu ma tyle, ile były warte Twoje "
        "inwestycje (od początku historii: tyle, ile wtedy wpłaciłeś), każda wpłata dokupuje ją tego samego dnia, a "
        "każda wypłata sprzedaje. Wszystko w złotych po średnim kursie NBP, więc zmiany kursów walut też się liczą. "
        "Każdy rachunek liczony jest osobno, więc pieniądze wpłacone na IKE są na IKE także w alternatywie. Gdy "
        "wypłata jest większa niż wartość alternatywy, brakująca kwota jest długiem bez odsetek, spłacanym z kolejnych "
        "wpłat."
    ),
    "whatif_lines": (
        "S&P 500: indeks z dywidendami (^SP500TR). MSCI World: fundusz iShares Core MSCI World (IWDA, akumulujący). "
        "WIG20TR: certyfikaty Beta ETF WIG20TR, od 7.01.2019. Złoto: cena 1 g złota z NBP, od 2.01.2013. Obligacje "
        "skarbowe: seria wybranego typu z miesiąca każdej wpłaty. Skarpeta: pieniądze bez oprocentowania. S&P 500 to "
        "indeks bez kosztów, a wyniki funduszy są już po ich kosztach, więc indeks ma drobną przewagę."
    ),
    "whatif_unit": (
        "Wynik: wartość minus wartość z początku okresu i minus wpłaty netto. Wpłaty są dla każdej linii te same, "
        "więc Skarpeta zawsze pokazuje zero (przy włączonym „Po inflacji” schodzi pod zero: tyle zjadła inflacja). "
        "Wartość: ile te pieniądze byłyby warte. Zwrot %: ile zarobiła sama inwestycja od początku okresu (TWR), "
        "niezależnie od tego, kiedy i ile wpłacałeś. Dlatego kolejność linii może być inna niż przy wyniku w złotych: "
        "tam liczy się też, ile pieniędzy pracowało w lepszych i gorszych miesiącach."
    ),
    "whatif_bond_type": (
        "Typ obligacji dla linii „Obligacje skarbowe”: każda wpłata kupuje serię tego typu z miesiąca wpłaty "
        "(w ułamkach obligacji), odsetki i wykupy od razu kupują bieżącą serię, a wypłata wykupuje najstarsze "
        "obligacje przed terminem, z opłatą i podatkiem."
    ),
    "whatif_end_value": "Wartość na koniec okresu; przy „Na rękę” po podatku od sprzedaży wszystkiego dziś.",
    "whatif_tax": (
        "Podatek, gdyby sprzedać dziś wszystko w tej linii: 19% od zysku zwykłych rachunków (zyski i straty razem), "
        "10% od całego IKZE, przy obligacjach opłata i podatek za wcześniejszy wykup. Już odjęty od wartości na koniec."
    ),
    "whatif_result": "Wartość na koniec minus wartość z początku okresu i minus wpłaty netto w okresie.",
    "whatif_gap": "O ile więcej (plus) albo mniej (minus) niż w swoim portfelu miałbyś dziś w tej inwestycji.",
    "whatif_xirr": (
        "Roczna stopa zwrotu z uwzględnieniem dat i kwot wpłat i wypłat (XIRR), w wybranym okresie. Pokazywana dla "
        "okresów od roku."
    ),
    "whatif_fx": (
        "Jaka część wyniku wzięła się z samej zmiany kursów walut: za każdy dzień wartość w obcej walucie razy "
        "zmiana kursu NBP. Linie w złotych mają tu kreskę."
    ),
    "whatif_unsold": (
        "Dla każdej sprzedaży z okresu (także częściowej, bez technicznego zamknięcia przy splicie): ile byłyby dziś "
        "warte sprzedane akcje po dzisiejszej cenie i kursie NBP, razem z dywidendami, które by przyniosły (z Yahoo, "
        "po podatku pobieranym od dywidend tej spółki). Porównujemy to z pieniędzmi ze sprzedaży, zakładając, że od "
        "tego dnia zarabiały tyle co Twoje inwestycje (TWR). Dzięki temu sprzedaż nie wypada gorzej tylko dlatego, "
        "że rósł cały rynek."
    ),
    "whatif_purchases": (
        "Jeden zakup to jedna pozycja XTB kupiona w okresie (zlecenie zrealizowane w częściach to jeden zakup). Wynik "
        "do dziś albo do sprzedaży: wartość albo pieniądze ze sprzedaży minus koszt, w złotych z kursem walut. Bez "
        "dywidend, których nie da się pewnie przypisać do jednego zakupu."
    ),
    "whatif_timing": (
        "Te same inwestycje i te same dzienne stopy zwrotu (TWR), ale wpłaty z okresu rozłożone na równe kwoty "
        "pierwszego dnia każdego miesiąca. Wypłaty zostają w swoich dniach. Plus oznacza, że Twoje terminy wpłat "
        "dały więcej niż równe raty."
    ),
    "whatif_costs": (
        "Pobrane kwoty, które są w danych: podatek od dywidend pobrany za granicą, podatek od odsetek od wolnych "
        "środków XTB, podatek od odsetek z obligacji, opłaty (np. SEC fee) i prowizje, w złotych po kursie NBP z "
        "dnia przed operacją. Do tego szacunek PIT-38 od sprzedaży w każdym roku (19% od zysku netto zwykłych "
        "rachunków). Nie obejmuje dopłaty podatku od dywidend w Polsce ani kosztu przewalutowania."
    ),
    "whatif_wrappers": (
        "Podatek, którego nie zapłaciłeś, bo pieniądze były na IKE lub IKZE: 19% od zysku ze sprzedaży w każdym roku "
        "i dopłata podatku od dywidend (19% minus podatek pobrany za granicą). Przy „Na rękę” także 19% od zysku, "
        "który wciąż masz, minus 10% podatku od całego IKZE przy wypłacie. Nie obejmuje ulgi w PIT za wpłaty na IKZE."
    ),
    "whatif_average": "Wynik inwestycji w okresie podzielony przez liczbę dni kalendarzowych i miesięcy okresu.",
    "whatif_first_1000": (
        "1000 zł razy (1 + TWR okresu): tyle byłoby dziś warte 1000 zł wpłacone pierwszego dnia okresu, bez żadnych "
        "wypłat, przy stopie zwrotu Twoich inwestycji."
    ),
    "whatif_extremes": (
        "Dzień: wynik w złotych (zmiana wartości bez wpłat i wypłat) i jego TWR. Miesiąc: TWR z kalendarza zwrotów. "
        "Seria: najdłuższy ciąg dni handlowych z dodatnim wynikiem."
    ),
    "whatif_inflation": (
        "Wynik nominalny minus wynik realny (w dzisiejszych złotych): o tyle mniej są dziś warte wpłacone pieniądze "
        "niż w dniu wpłaty. Nie zależy od przełącznika „Po inflacji”."
    ),
    "whatif_goal": (
        "Wyliczenie na podstawie założeń, nie prognoza ani porada: co miesiąc wartość rośnie zgodnie z roczną stopą "
        "(procent składany co miesiąc) i dochodzi wpłata. Domyślnie cel to następne pełne 100 000 zł, wpłata to "
        "średnia miesięczna wpłata netto z ostatnich 12 miesięcy (przy krótszej historii od pierwszej wpłaty), a stopa "
        "to „Rocznie od początku” Twoich inwestycji (przy „Po inflacji” realna). Cel i założenia zmienisz pod kartą; "
        "zapisują się lokalnie w ustawieniach."
    ),
    # Optymalizacja podatkowa (D-109)
    "tax_method": (
        "Wskazane pozycje: najstarszą pozycję instrumentu sprzedasz w dowolnej części, a nowszą w całości, wskazując "
        "ją w aplikacji mobilnej XTB. Od najstarszej (FIFO): same zlecenia na liczbę sztuk, także na platformie w "
        "przeglądarce; żeby dojść do nowszej pozycji ze stratą, sprzedajesz też starsze."
    ),
    "tax_inputs": (
        "Czego nie ma w danych z XTB albo co warto poprawić: straty z lat ubiegłych, które możesz jeszcze odliczyć, i "
        "wynik u innych brokerów. Zapisują się lokalnie w ustawieniach, osobno dla każdego roku podatkowego."
    ),
    "tax_losses": (
        "Ile z tej straty możesz jeszcze odliczyć w tym roku. Wyliczone z zaimportowanej historii, przy założeniu, że "
        "późniejsze zyski zmniejszałeś najstarszą stratą. Popraw według swoich PIT-38, jeśli odliczałeś inaczej. "
        "Stratę odlicza się przez 5 lat: po najwyżej 50% rocznie albo raz w całości, do 5 mln zł."
    ),
    "tax_other": (
        "Zysk (plus) albo strata (minus) ze sprzedaży u innych brokerów w tym roku: trafia do tego samego PIT-38."
    ),
    "tax_net": (
        "Zyski minus straty ze sprzedaży, które rozliczą się w tym roku, na zwykłych rachunkach i u innych brokerów, w "
        "złotych po kursie NBP z dnia przed transakcją. Bez IKE i IKZE, dywidend i obligacji."
    ),
    "tax_now": "19% wyniku roku po odliczeniu strat z lat ubiegłych, jeśli do końca roku nic już nie sprzedasz.",
    "tax_after": "Ten sam podatek po sprzedaży pozycji z listy niżej.",
    "tax_last_day": (
        "Ostatnia sesja, na której możesz sprzedać, żeby transakcja rozliczyła się w tym roku; dla podatku liczy się "
        "dzień rozliczenia, a nie zlecenia. USA: 1 dzień roboczy, Warszawa, Londyn i Niemcy: 2 dni. Pokazana jest "
        "najwcześniejsza data wśród giełd, na których coś masz; każda pozycja ma swoją w tabeli. Zostaw sobie zapas."
    ),
    "tax_sell": (
        "Aplikacja wybiera pozycje, które najmniejszą sprzedażą sprowadzają podatek do zera: najpierw te z "
        "największą stratą na każdą sprzedaną złotówkę, i tylko tyle sztuk, ile trzeba. Pomija te, których "
        "odkupienie kosztuje więcej, niż wynosi oszczędność. Gdy przepada stara strata, szuka zysków, które ją "
        "wykorzystają. Listę możesz zmienić."
    ),
    "tax_pick": (
        "Kwota przy pozycji to wynik sprzedaży całości. Ile sztuk wystarczy sprzedać, pokazuje tabela niżej."
    ),
    "tax_reset": "Wraca do listy zaproponowanej przez aplikację i liczonej na bieżąco.",
    "tax_bought": (
        "Dzień zakupu pozycji. Przy FIFO: od najstarszej do ostatniej, na której sprzedaż się kończy; ta ostatnia "
        "może być sprzedana tylko częściowo. Łączną liczbę podaje kolumna Sztuk."
    ),
    "tax_portion": (
        "Ile sztuk sprzedać. „4 z 5” to część pozycji (przy FIFO: wszystkich sztuk instrumentu na rachunku): tyle "
        "wystarczy, a reszta zostaje u Ciebie. Nowszej pozycji XTB nie zamknie w części, dopóki masz starszą tego "
        "samego instrumentu na tym rachunku."
    ),
    "tax_gain": (
        "Wartość dziś minus koszt zakupu z prowizją, w złotych po kursie NBP z dnia przed transakcją, jak w PIT-38."
    ),
    "tax_saving": (
        "O ile mniejszy będzie podatek dzięki tej sprzedaży, licząc po kolei od góry tabeli. Przy przepadającej "
        "stracie: podatek, którego nie zapłacisz w przyszłości. Minus oznacza, że sprzedaż zwiększa podatek."
    ),
    "tax_fx_cost": (
        "Dwa przewalutowania po 0,5% (sprzedaż i ponowny zakup), gdy waluta rachunku jest inna niż instrumentu. Nie "
        "obejmuje różnicy między ceną kupna a ceną sprzedaży ani prowizji XTB (0,2% po przekroczeniu 100 tys. euro "
        "obrotu w miesiącu)."
    ),
    "tax_sell_by": (
        "Ostatnia sesja na giełdzie tego instrumentu, na której możesz sprzedać, żeby transakcja rozliczyła się "
        "jeszcze w tym roku."
    ),
    "tax_bill": (
        "Droga od wyniku sprzedaży do podatku, teraz i po sprzedaży pozycji z listy. Podatek od dywidend liczy się "
        "osobno i strata go nie zmniejsza (strona Dywidendy)."
    ),
    # --- "Portfele modelowe" (R-017, D-116) ---------------------------------------------------------------------------
    "model_choice": (
        "Gotowe portfele z kalkulatora portfela Marcina Iwucia, pogrupowane jak w źródle: ostrożne, umiarkowane i "
        "agresywne. To przykłady, nie rekomendacja. Własny model dopiszesz w pliku config/model_portfolios.yaml w "
        "katalogu danych: nazwa i udziały klas w procentach, np. {equity_global: 70, edo: 30}. Pod kluczem gotowego "
        "portfela możesz tam też wpisać jego nowsze udziały."
    ),
    "model_bank_cash": (
        "Gotówka z kont bankowych liczy się razem z rachunkami XTB i obligacjami. Wyłącz, jeśli to poduszka "
        "finansowa: portfele modelowe jej nie obejmują, więc porównasz wtedy same inwestycje."
    ),
    "model_closest": (
        "Model, do którego Twój portfel jest najbliżej, liczony na pięciu grupach: akcje, obligacje, złoto i "
        "surowce, gotówka, krypto. Grupy decydują o ryzyku portfela; dokładny podział na klasy pokazuje tabela niżej. "
        "Żaden z gotowych modeli nie ma krypto, więc liczy się ono jako różnica od każdego z nich."
    ),
    "model_distance": (
        "Jaką część portfela trzeba by przenieść do innych klas, żeby mieć dokładnie udziały wybranego modelu. 0% to "
        "portfel taki jak model, 100% to portfel bez niczego wspólnego z modelem."
    ),
    "model_shift": (
        "Ile sprzedać i ile kupić w każdej klasie, żeby portfel o dzisiejszej wartości miał udziały modelu. Sprzedaż "
        "i zakup sumują się do zera. To, co jest poza modelem albo bez klasy, sprzedaje się w całości."
    ),
    "model_buy": (
        "Ile dokupić w każdej klasie, żeby dojść do udziałów modelu bez sprzedawania czegokolwiek. Najpierw płaci za "
        "to gotówka, która w modelu nie ma miejsca (np. wolne środki na rachunku XTB); reszta to nowe pieniądze. To, "
        "co jest poza modelem albo bez klasy, zostaje."
    ),
    "model_deposit": (
        "Jak podzielić wpłatę, żeby portfel był jak najbliżej modelu bez sprzedawania: pieniądze idą do klas, których "
        "brakuje najbardziej, i żadna nie przekracza swojego udziału."
    ),
    "model_counted": (
        "Twoje klasy policzone w klasach modelu. Klasa trafia do najbliższej szerszej klasy modelu (np. akcje USA do "
        "akcji rynków rozwiniętych). Akcje globalne przy modelu z rynkami rozwiniętymi i wschodzącymi dzielą się "
        "90/10, mniej więcej jak indeks MSCI ACWI. „≈” oznacza przybliżenie: model nie ma takiej klasy, więc liczy "
        "się w jego klasach z tej samej grupy, np. EDO jako obligacje USA. Klasa z grupy, której model w ogóle nie ma "
        "(np. gotówka albo złoto przy Klasyku 60/40), jest „poza modelem”: model chce jej 0%, więc przesunięcie ją "
        "sprzedaje, a gotówka idzie najpierw na zakupy."
    ),
    "model_classes": (
        "Klasę instrumentu ustala aplikacja: akcje po giełdzie, fundusze po indeksie lub rynku w nazwie, obligacje "
        "skarbowe po typie (EDO, COI, ROS i ROD liczą się jako EDO, pozostałe jako obligacje polskie), a gotówka z "
        "rachunków XTB i kont bankowych to klasa Gotówka (w źródle: depozyt). Krypto to klasa spoza źródła, z "
        "własną grupą: możesz ją dodać do własnego modelu (crypto). Błędną klasę poprawisz w pliku "
        "config/instruments.yaml, np. ABCD.UK: {model_class: equity_us}. "
        "Fundusze lewarowane i to, czego reguły nie znają, zostają bez klasy."
    ),
    "model_ranking": (
        "Modele według profilu ryzyka, w każdym od najbliższego Twojemu portfelowi; kliknięcie nagłówka zmienia "
        "kolejność. Różnica w grupach to porównanie akcji, obligacji, złota i surowców oraz "
        "gotówki; różnica w klasach uwzględnia też podział wewnątrz grup."
    ),
    # --- net worth (Majątek, D-143) ----------------------------------------------------------
    "wealth_periods": (
        "1M: ostatni miesiąc. 3M: trzy miesiące. YTD: od początku bieżącego roku. 1R: ostatni rok. 3L: trzy lata. "
        "Maks.: cała historia. Okres dotyczy kafelków, zmiany i wykresów; składniki i pasek poniżej są na dziś."
    ),
    "wealth_net": (
        "Wszystko, co masz (portfel i pozostałe składniki, w Twoich udziałach), minus to, co jesteś winien. "
        "Wartość na koniec wybranego okresu; pod spodem zmiana w tym okresie."
    ),
    "wealth_assets": (
        "Portfel (inwestycje i gotówka) oraz nieruchomości, ziemia, samochody i inne składniki, każdy w Twoim "
        "udziale, bez odejmowania długów."
    ),
    "wealth_debts": (
        "Ile jeszcze jesteś winien: salda kredytów i pożyczek w Twoim udziale. Wzrost długu jest pokazany na "
        "czerwono, spłata na zielono."
    ),
    "wealth_gain": (
        "Zysk (+) albo strata (−) w wybranym okresie na rzeczach, które wpisujesz na tej stronie, bez portfela: o ile "
        "zmieniły się ich wyceny, odkąd je masz. Pieniądze wydane na zakup i wykończenie się nie liczą. To ta sama "
        "kwota co „Zmiana wycen” niżej."
    ),
    "wealth_why": (
        "Z czego wzięła się zmiana wartości tego, co wpisujesz na tej stronie. Bez akcji, obligacji i kont bankowych: "
        "wynik inwestycji jest na stronie Portfel. Dlatego suma jest inna niż zmiana w kafelku „Majątek netto”, który "
        "liczy wszystko. Na zielono i czerwono są zyski i straty oraz długi, a pieniądze wydane na zakup i wykończenie "
        "mają osobny kolor."
    ),
    "wealth_valuations": (
        "O ile więcej (+) albo mniej (−) są warte rzeczy, odkąd je masz: mieszkania, ziemia, samochody, złoto. Liczy "
        "się tu też nowa wartość wpisana po remoncie, dopłaty do PPK i dokupione złoto, bo podnoszą wartość rzeczy, "
        "oraz różnice kursowe na długach w obcej walucie."
    ),
    "wealth_traded": (
        "Rzeczy, które przybyły w tym okresie, minus te, które sprzedałeś. Każda liczy się całą swoją wartością: "
        "kupiona z pierwszego dnia, w którym ją masz, a sprzedana z ostatniego. To nie jest zysk ani strata. Minus "
        "oznacza, że sprzedane były warte więcej niż kupione."
    ),
    "wealth_finishing": (
        "Cena z wykończeniem minus cena od dewelopera, czyli tyle wydałeś na wykończenie. To Twoje pieniądze, a nie "
        "wzrost ceny, więc nie ma ich w „Zmiana wycen”. Liczą się od dnia zakupu, jakbyś od razu kupił gotowe "
        "mieszkanie."
    ),
    "wealth_finish_box": (
        "Zaznacz, jeśli wpisujesz cenę od dewelopera razem z kosztem prac. Aplikacja policzy mieszkanie tak, jakbyś od "
        "razu kupił je gotowe za tę kwotę. Dzień nic tu nie zmienia, możesz zostawić dzisiejszy. Wycenę "
        "rzeczoznawcy zapisz osobno, z późniejszą datą i bez zaznaczenia."
    ),
    "wealth_repaid": (
        "O ile spadły salda długów wpisanych na tej stronie, czyli spłacony kapitał, bez odsetek."
    ),
    "wealth_borrowed": (
        "Kredyty i pożyczki, które przybyły w tym okresie, oraz długi, które urosły. Z minusem, bo dług zmniejsza to, "
        "co masz."
    ),
    "wealth_things": (
        "Tylko to, co wpisujesz na tej stronie: mieszkania, ziemia, samochody, złoto i inne rzeczy, w Twoich "
        "udziałach. Bez inwestycji, obligacji i kont bankowych. Rzecz kupiona podnosi linię o całą swoją wartość, a "
        "sprzedana znika z niej."
    ),
    "wealth_things_view": (
        "Razem: wartość wszystkich rzeczy dzień po dniu, a przerywana linia to ta sama wartość minus długi. Skład: "
        "słupki z rodzajami rzeczy na koniec każdego dnia, tygodnia lub miesiąca; długi są pod zerem."
    ),
    "wealth_over_time": (
        "Majątek netto dzień po dniu albo jego skład. Wpisana wartość obowiązuje do kolejnego wpisu; wycena "
        "automatyczna zmienia się razem z publicznymi cenami (złoto co dzień roboczy, reszta zwykle raz w miesiącu)."
    ),
    "wealth_view": (
        "Netto: jedna linia, aktywa minus długi. Skład: słupki z częściami majątku na koniec każdego dnia, "
        "tygodnia lub miesiąca; długi są pod zerem."
    ),
    "wealth_composition": (
        "Z czego składają się dziś Twoje aktywa, czyli wszystko, co masz, przed odjęciem długów. Liczą się tylko "
        "Twoje udziały."
    ),
    "wealth_add": (
        "Mieszkanie, dom, działka, samochód, złoto, PPK albo cokolwiek innego, a także kredyt lub pożyczka. Najpierw "
        "wybierasz, co to jest."
    ),
    "wealth_update": (
        "Nowa wartość rzeczy albo nowe saldo kredytu, miejsce parkingowe i komórka mieszkania, a także poprawki, dzień "
        "sprzedaży i usuwanie. Wybierasz, czego dotyczy zmiana."
    ),
    "wealth_kind": (
        "Rodzaj składnika. Od niego zależy, do której części majątku należy."
    ),
    "wealth_name": (
        "Twoja nazwa składnika albo długu, np. „Mieszkanie na Polnej”. Musi być inna niż pozostałe."
    ),
    "wealth_currency": (
        "Waluta, w której wpisujesz wartość albo saldo. Na złote przelicza ją kurs NBP z danego dnia."
    ),
    "wealth_share": (
        "Jaka część należy do Ciebie, np. 50% przy wspólnym mieszkaniu. Do majątku wlicza się tylko ta część."
    ),
    "wealth_since": (
        "Od kiedy to masz. Puste: od dnia pierwszej wpisanej wartości. Przed pierwszą wartością aplikacja "
        "przyjmuje ją także dla wcześniejszych dni."
    ),
    "wealth_until": (
        "Dzień sprzedaży. Od tego dnia składnik nie liczy się do majątku, a w przeszłości zostaje. Cenę sprzedaży "
        "możesz zapisać jako wartość z tą datą. Puste: nadal go masz."
    ),
    "wealth_linked": (
        "Rzecz, na którą jest ten dług, np. mieszkanie przy kredycie hipotecznym. Dług liczy się wtedy od "
        "pierwszego dnia tej rzeczy."
    ),
    "wealth_value": (
        "Twoja część wartości przeliczona na złote po kursie NBP. Długi są ze znakiem minus."
    ),
    "wealth_amount": (
        "Wartość całej rzeczy albo całe saldo długu, nie Twoja część: udział aplikacja policzy sama. W walucie "
        "składnika."
    ),
    "wealth_date": (
        "Dzień, którego dotyczy kwota. Obowiązuje do kolejnego wpisu; przy wycenie automatycznej zmienia się od "
        "niego razem z cenami."
    ),
    "wealth_status": (
        "Czy warto coś zrobić. Wartość wpisana starsza niż rok albo saldo długu starsze niż 90 dni to „nieaktualne”. "
        "Wycena automatyczna ostrzega, gdy brakuje cen albo znanej wartości, lub gdy ceny są stare."
    ),
    "wealth_method": (
        "Automatycznie: aplikacja liczy wartość z publicznych cen (sprzedaży nieruchomości, złota w NBP, aut "
        "używanych). Wpisuję wartość sam: liczy się tylko to, co wpiszesz."
    ),
    "wealth_county": (
        "Miasto na prawach powiatu albo powiat, w którym to jest. Możesz wpisać też nazwę miasteczka. Aplikacja "
        "pobiera ceny z całego powiatu."
    ),
    "wealth_area": (
        "Powierzchnia mieszkania w metrach. Porównywane są sprzedaże o metrażu większym lub mniejszym najwyżej o "
        "jedną czwartą."
    ),
    "wealth_area_premises": (
        "Powierzchnia lokalu w metrach. Porównywane są sprzedaże o metrażu większym lub mniejszym najwyżej o połowę."
    ),
    "wealth_area_farmland": "Powierzchnia w hektarach. 1 ha to 10 000 m².",
    "wealth_soil": (
        "Klasa gleby, jeśli ją znasz: dobra (klasy I do IIIa), średnia (IIIb i IV), słaba (V i VI). Według niej "
        "dobierane są ceny ziemi z GUS. Klasy są w wypisie z ewidencji gruntów."
    ),
    "wealth_grams": (
        "Sama waga złota, bez domieszek i kamieni. Uncja to 31,1 g. Próba 585 oznacza, że w 10 g wyrobu jest "
        "5,85 g złota."
    ),
    "wealth_make": "Tak jak na Otomoto, np. „Mercedes-Benz” albo „Volkswagen”. Służy do sprawdzania cen ofert.",
    "wealth_model": "Sam model, bez wersji i silnika, np. „Octavia” albo „Seria 3”. Służy do sprawdzania cen ofert.",
    "wealth_year": "Rok produkcji auta. Służy do sprawdzania cen ofert; wartość liczy się od znanej kwoty.",
    "wealth_offers": (
        "Podpowiedź to cena środkowa z ofert: połowa sprzedających chce więcej, połowa mniej. Możesz ją zmienić, "
        "np. obniżyć za duży przebieg. Od tego dnia aplikacja przesuwa kwotę tak, jak zmieniają się ceny aut."
    ),
    "wealth_loss": (
        "Ile wartości auto traci co roku przez sam wiek, poza zmianami cen na rynku. Opublikowane szacunki utraty "
        "od 48% do 60% w pięć lat to od 12% do 17% rocznie."
    ),
    "wealth_place": (
        "Zawęża porównanie do podobnej okolicy, gdy jest tam co najmniej 15 sprzedaży z ostatniego roku; inaczej "
        "liczy się cały powiat. Okolice pobierają się po wybraniu powiatu, a w trybie offline po kliknięciu „Pobierz "
        "okolice”."
    ),
    "wealth_known": (
        "Np. cena zakupu albo wycena rzeczoznawcy, za całość. Aplikacja przesuwa ją tak, jak zmieniały się ceny. "
        "Tylko w ten sposób uwzględni stan i wiek Twojej rzeczy. Mieszkanie od dewelopera: zaznacz rynek "
        "pierwotny, a formularz zapyta osobno o cenę i o wykończenie."
    ),
    "wealth_parking_place": (
        "Miejsce parkingowe należy do mieszkania, więc dolicza się do jego wartości przez cały czas, od kiedy je masz. "
        "Garaż albo miejsce, które chcesz widzieć jako osobną rzecz, dodaj przyciskiem „Dodaj” jako „Garaż”."
    ),
    "wealth_parking_sales": (
        "Wycena z cen sprzedaży to mediana (cena środkowa) miejsc w halach garażowych sprzedanych w ostatnim roku w "
        "tej okolicy, a gdy jest ich za mało, w całym powiecie. Zmienia się razem z cenami mieszkań. Zamknięty garaż "
        "bywa dwa razy droższy: wpisz wtedy jego wartość albo dodaj go osobno."
    ),
    "wealth_parking_places": "Ile miejsc parkingowych należy do mieszkania. Cena jednego jest mnożona przez tę liczbę.",
    "wealth_parking": (
        "Ile zapłaciłeś albo ile jest dziś warte, w walucie mieszkania. Jeśli masz kilka miejsc, wpisz sumę. Kwota "
        "jest stała: zmieni się dopiero, gdy wpiszesz inną."
    ),
    "wealth_storage": (
        "Ile zapłaciłeś albo ile jest dziś warta, w walucie mieszkania. Aplikacja jej nie wycenia: komórki rzadko "
        "sprzedaje się osobno, a ich ceny różnią się za bardzo, także w przeliczeniu na metr. Kwota jest stała: zmieni "
        "się dopiero, gdy wpiszesz inną."
    ),
    "wealth_storage_area": (
        "Ile metrów ma komórka. Możesz zostawić puste: metraż widać przy jej wartości, ale niczego nie zmienia w "
        "wyliczeniach."
    ),
    "wealth_market": (
        "Od kogo kupiłeś mieszkanie. Od dewelopera: podajesz cenę zakupu, a jeśli jest wykończone, także cenę z "
        "wykończeniem. Z drugiej ręki: wystarczy jedna wartość."
    ),
    "wealth_developer": (
        "Cena samego mieszkania w stanie deweloperskim, bez wykończenia. Jeśli garaż, miejsce parkingowe albo komórkę "
        "podajesz osobno, nie wliczaj ich tutaj."
    ),
    "wealth_developer_day": (
        "Kiedy ustalono tę cenę, np. dzień umowy z deweloperem. Od tego dnia aplikacja przesuwa ją razem z cenami. "
        "Puste: dzień z pola „Mam od”."
    ),
    "wealth_state": (
        "Mieszkanie bez wykończenia dodasz z samą ceną od dewelopera. Cenę z wykończeniem dopiszesz później."
    ),
    "wealth_finished": (
        "Cena od dewelopera razem z kosztem wykończenia. Aplikacja liczy mieszkanie tak, jakbyś od razu kupił je "
        "gotowe za tę kwotę. Masz wycenę rzeczoznawcy? Dopisz ją potem w „Zaktualizuj” jako nową wartość."
    ),
    "wealth_finished_day": (
        "Możesz zostawić puste. Ten dzień zostaje tylko w historii kwot i niczego nie zmienia w wyliczeniach: koszt "
        "prac liczy się od dnia zakupu, więc na wykresach nie ma skoku."
    ),
    "wealth_range": (
        "Wartość minus i plus typowa pomyłka, dla Twojego udziału. Szanse są mniej więcej pół na pół: w połowie "
        "sprawdzonych sprzedaży prawdziwa cena mieściła się w takim przedziale, a w połowie nie. Kreska: pomyłki nie "
        "da się zmierzyć albo (przy złocie) liczy się cena z rynku."
    ),
    "wealth_confidence": (
        "Jak bardzo można ufać wycenie. Przy nieruchomościach i ziemi aplikacja sprawdza to na prawdziwych "
        "sprzedażach. Typowa pomyłka to ta ze środka: połowa była mniejsza, a połowa większa. Wysoka pewność: typowa "
        "pomyłka do 10%. Średnia: do 25%. Niska: większa albo nie da się jej sprawdzić (tak jest przy aucie). Złoto ma "
        "wysoką, bo to cena kruszcu z NBP."
    ),
    "wealth_source": (
        "Na czym opiera się kwota: na publicznych cenach (i do kiedy sięgają), na tym, co wpisałeś, albo na "
        "portfelu."
    ),
    "wealth_estimated": (
        "Ta część majątku to wyliczenie z publicznych cen, a nie kwota, którą ktoś za Twoje rzeczy zapłacił. Może "
        "się różnić od tego, co dałoby się dostać."
    ),
    "wealth_edit": (
        "Wszystkie kwoty wpisane dla tej rzeczy. Zmieniasz komórki, dodajesz wiersz na dole, usuwasz zaznaczony ikoną "
        "kosza. „Zapisz zmiany” sprawdza tabelę i zapisuje ją w pliku asset_values.csv. Grosze po kropce (12345.67)."
    ),
}
