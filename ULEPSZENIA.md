# RoboDraw — co można ulepszyć

Przegląd kodu z 2026-11-30, gałąź `jpg-png` (commit `592f6d6`).

Punkty 1–3 są potwierdzone uruchomieniem planera i loadera na prostych kształtach. Pozostałe wynikają z lektury kodu. Punkt 4 wymaga sprawdzenia w RoboDK.

Proponowana kolejność: najpierw punkty 1 i 2. To czysty kod planera, da się go poprawić i pokryć testami bez RoboDK, a efekt widać na każdym rysunku.

## Wierność rysunku

### 1. Ścinane narożniki i limit 64 próbek

Miejsce: `robo_draw/core/planner.py:216` (`_samples`).

Ścieżka jest próbkowana równomiernie, maksymalnie 64 punktami, bez zachowania wierzchołków między segmentami.

- Kwadrat 100 mm: zamiast narożnika (100, 0) wychodzi ścięcie (95.24, 0) → (100, 1.59). Tak samo pozostałe narożniki.
- Zygzak z 200 wierzchołków (zęby 5 mm): zostaje 58 punktów.
- `--resolution` przestaje działać dla ścieżek dłuższych niż ok. 64 mm, bo liczba próbek jest już obcięta.

Poprawka: próbkować tylko krzywe, osobno każdy segment, a końce segmentów zawsze zachowywać. Odcinki `Line` nie wymagają próbkowania wcale.

### 2. Łączenie kresek do 3 mm pomija początek następnej

Miejsce: `robo_draw/core/planner.py:358` (`_motions_from_strokes`), stała `JOIN_MM = 3.0`.

Gdy kolejna kreska zaczyna się bliżej niż `JOIN_MM` od końca poprzedniej, planer nie emituje ruchu do jej początku. Pisak jedzie od razu do jej końca.

- Dwie równoległe linie odległe o 2,5 mm: druga jest rysowana jako przekątna z (50, 0) do (0, 2.5).
- Kropka blisko końca poprzedniej kreski znika całkiem, bo kropkę stawia tylko ruch `travel`.

Poprawka: zejść z progiem do szerokości pisaka (ok. 0,3–0,5 mm), zrobić go opcją i dorysowywać odcinek do `stroke.start`, gdy przerwa jest niezerowa.

### 3. Transformacje SVG są ignorowane

Miejsce: `robo_draw/core/drawings/svg.py:14` (`svgpathtools.svg2paths`).

Ścieżka `M0 0 L10 0` w `<g transform="translate(100,50) scale(2)">` wczytuje się jako 0 → 10 zamiast 100 → 120. Pliki z Inkscape często mają transformacje na warstwach, więc elementy mogą wylądować w złym miejscu lub w złej skali względem siebie.

Poprawka: wczytywać przez `svgpathtools.Document`, które spłaszcza transformacje grup, albo stosować je ręcznie.

Powiązane: `viewBox` i jednostki dokumentu (mm / px) też nie są brane pod uwagę. Z `--setup` nie ma to znaczenia, bez niego rysunek w px wyjdzie w innej skali, niż sugeruje plik.

### 4. Prawdopodobne lustrzane odbicie (do sprawdzenia w RoboDK)

Miejsce: `robo_draw/core/robo_drawer.py:338-341` (`_pen_pose`), `robo_draw/core/sheet_setup.py:62` (`fit_paths`).

Oś Y w SVG i w obrazach rastrowych rośnie w dół. Program mapuje ją wprost na kierunek nauczonej „lewej krawędzi”, liczony od dolnego rogu kartki. Góra rysunku trafia więc na dół kartki, czyli obraz jest odbity.

Na dudku tego nie widać. Test: narysować tekst albo literę „F”.

Poprawka: odwrócić Y w `fit_paths` (`y → ymax − y`) albo zmienić instrukcję uczenia tak, żeby początek był w lewym górnym rogu.

## Bezpieczeństwo ruchu i API

### 5. Brak zatrzymania

Miejsce: `robo_draw/api.py:334` (`/stop`).

`/stop` jest atrapą, a `Ctrl+C` w CLI nie zatrzymuje ramienia. Przy prawdziwym robocie to najważniejszy brak.

Poprawka: flaga anulowania (`threading.Event`) sprawdzana w pętli `_execute_plan`, wywołanie `robot.Stop()`, podniesienie pisaka. W CLI obsłużyć `KeyboardInterrupt` tak samo.

### 6. `_go_home` połyka wyjątek

Miejsce: `robo_draw/core/robo_drawer.py:463-470`.

Po nieudanym dojeździe do pozycji domowej rysowanie startuje mimo to, a `/home` zwraca sukces. Wyjątek powinien iść dalej.

### 7. Brak sprawdzenia osiągalności przed startem

Nieosiągalny punkt wychodzi dopiero w połowie rysunku, z pisakiem na papierze. Przed opuszczeniem pisaka warto przejść cały plan przez `SolveIK` / `MoveL_Test` i odmówić startu, gdy któryś punkt nie ma rozwiązania.

### 8. Zapis pliku pod nazwą od klienta

Miejsce: `robo_draw/api.py:202`, `robo_draw/api.py:275`.

Plik jest zapisywany jako `temp_dir / svg_file.filename`. Nazwa z `../` pozwala pisać poza katalog tymczasowy, a serwer słucha na `0.0.0.0` bez autoryzacji i steruje fizycznym robotem.

Poprawka: generować własną nazwę (`tempfile.NamedTemporaryFile` z zachowanym rozszerzeniem), domyślnie słuchać na `127.0.0.1`, dodać choćby token w nagłówku.

### 9. Blokowanie pętli zdarzeń

Miejsce: `robo_draw/api.py` — `/draw/sync`, `/connect`, `/home`.

Endpointy są `async def`, ale wywołują blokujący kod RoboDK. `/draw/sync` trzyma też `_lock` przez cały rysunek. W tym czasie `/status` wisi, a obiecane 409 nie wraca.

Poprawka: zwykłe `def` (FastAPI uruchomi je w puli wątków) albo `run_in_threadpool`; blokadę trzymać tylko na czas zmiany stanu.

## Mniejsze rzeczy

- **2-opt robi najwyżej 8 poprawek** (`planner.py:334-350`). Po każdej poprawce przerywa obie pętle, a zewnętrzna ma 8 obrotów. Koszt da się liczyć przyrostowo, bo zmieniają się tylko dwa połączenia, i wtedy iterować do zbieżności.
- **Kolejność zawsze zaczyna od kreski nr 0** (`planner.py:284`), a nie od najbliższej rogu kartki. Okrąg zawsze startuje w tym samym punkcie zamiast w najbliższym kursora.
- **PNG/JPG daje podwójną kreskę** (`drawings/raster.py`). Cienka linia jest objeżdżana z obu stron. Szkieletyzacja dałaby jedną linię środkową; wypełnienia można by kreskować.
- **Wizualna symulacja stawia piksel tylko na końcach ruchów** (`robo_drawer.py:355`), nie wzdłuż kreski, i robi to, zanim ramię tam dojedzie.
- **Stałe wpisane w kod:** pozycja domowa, prędkości, zaokrąglenie 1 mm na papierze. Miejsce na nie jest w `RoboDrawerSettings` albo w `sheet.json`.
- **Brak walidacji opcji:** `scale=0` po cichu staje się 1, ujemna skala odbija rysunek. W API domyślne `approach_dist` to wciąż `-10`.
- **Rysunek zawsze ląduje w rogu kartki.** Przydałoby się centrowanie i automatyczny obrót o 90°, gdy poziomy rysunek trafia na pionową kartkę.
- **Martwy kod:** ok. 110 linii IK w `robo_drawer.py:343-461` (`_move_joints`, `_solve_ik_stable`, `_is_solution_valid`, `_joint_distance`, pamięć podręczna IK, import `numpy`), `get_points_from_path` w `utils.py`, model `DrawRequest` w `api.py`. `/draw` i `/draw/sync` to dwie kopie tego samego kodu.
- **Brak podglądu bez RoboDK.** `--dry-run` zapisujący plan jako SVG, z długością kresek i przelotów, ułatwiłby testy i dobór parametrów.
- **API nie przyjmuje `sheet.json`**, więc nie dopasowuje rysunku do kartki. Brakuje też postępu w `/status`.
- **Nazwa `--svg-path` / `svg_path`** przyjmuje już PNG i JPG; mógłby to być argument pozycyjny.

## Środowisko i testy

- `pytest` nie jest w zależnościach projektu (brak grupy `dev`).
- Lokalny `.venv` nie ma `cv2`; wystarczy `uv sync`.
- W czystym środowisku 8 testów przechodzi.
- Testy obejmują planer, raster i geometrię kartki. Nie ma testów `RoboDrawer` (wystarczyłby atrapowy robot zapisujący ruchy) ani API (`TestClient`).
- Brakuje `[project.scripts]` w `pyproject.toml`, stąd długie `python -m robo_draw.main`.
- Pliki logów (`RoboDraw*.log`, `.__RoboDraw*.lock`) leżą w katalogu projektu.
