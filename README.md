# FE Gradiva – ChatGPT MCP for TrueNAS

Private, read-only FE study-materials MCP server for TrueNAS SCALE 25.10. Syncthing continues managing the FE dataset. Google Drive is unnecessary.

**Release:** `1.3.1` (do not assume deployed on TrueNAS until you explicitly update the app).

## Features

- Read `.pdf`, `.md`, `.txt`, `.py`, `.tex`, `.csv`, `.json` and `.log` files from one restricted FE root.
- Index document text and handwritten-page occupancy in persistent SQLite FTS5; inotify plus 180-second fallback rescan.
- Skip unfilled pages of large square-grid notebooks. Contents of handwriting are **not OCR'd**; manually inspected pages may be labeled in the index.
- Find documents by subject/type, report ambiguous names and penalize empty 1000-page templates (`resolve_document`).
- Find exact exercise references (`find_exercise`); image-only pages explicitly require visual verification.
- Render a full PDF page (`view_pdf_page`) or a normalized 0–1 crop (`view_pdf_region`) as bounded JPEG/PNG.
- File-change dates are **not** evidence of studying; page comparisons only track changes observed *since initial indexing*.
- Nothing writes to the FE dataset; optional `annotate_page` saves labels *only to the separate SQLite index*.

## TrueNAS deployment

1. Leave the installed version running until the new image is published and tests pass. Back up the private SQLite index before updating.
2. In **Apps → Installed**, back up the working Compose configuration of `fe-gradiva-chatgpt`.
3. Ensure these paths exist on the TrueNAS host:

   ```sh
   sudo install -d -m 750 /mnt/tank/apps/fe-mcp/index
   sudo test -d /mnt/tank/sync/FE && echo 'FE folder OK'
   sudo test -s /mnt/tank/apps/fe-mcp/secrets/openai_api_key && echo 'Tunnel key OK'
   ```
4. Copy [deploy/truenas-compose.yaml](deploy/truenas-compose.yaml) to **Apps → Installed → fe-gradiva-chatgpt → Edit**, replacing `tunnel_TVOJ_ID` with your already-created OpenAI tunnel ID. Preserve the secret **as a file**; never paste API keys into YAML/GitHub.
5. `Save` to start `ghcr.io/lukacek/fe-chatgpt:1.3.1` (the workflow builds from `Dockerfile` during CI). The GHCR package must be public for anonymous pull; if private, authenticate TrueNAS against GHCR before updating.
6. Verify `fe-server` shows healthy and `tunnel-client` shows Up. ChatGPT → Plugins → FE Gradiva → **Refresh** to discover the new tools.

   ```sh
   sudo docker ps -a --filter name=ix-fe-gradiva-chatgpt
   sudo docker logs --tail 80 ix-fe-gradiva-chatgpt-fe-server-1
   sudo docker logs --tail 80 ix-fe-gradiva-chatgpt-tunnel-client-1
   ```

### Rollback

Restore the backed-up previous YAML in the same TrueNAS app and Save. The new index is only in `/mnt/tank/apps/fe-mcp/index`; it is independent of the source FE folder. **Do not run `docker system prune --volumes`**. Do not start two tunnel clients with the same tunnel ID.

## API tools

`server_info`, `index_status`, `refresh_index`, `list_files`, `recent_files`, `recent_activity`, `file_info`, `populated_pages`, `search_files`, `find_study_context`, `resolve_document`, `find_exercise`, `read_document`, `view_pdf_page`, `view_pdf_region`, `annotate_page`.

**Source verification:** If a PDF is scanned or handwritten, the tools cannot know exercise text without viewing the original image; `find_exercise` will not invent a match. Responses should cite `path` and `page`.

## Local development

```sh
python -m pip install -r requirements.txt pytest
pytest -q
docker build -t fe-chatgpt:local .
```

GitHub Actions checks Python tests and container build. Main and pull requests run the tests and verify the image without publishing. To publish an immutable version, push a new `vX.Y.Z` release tag; this updates the version tag, not `latest`. No API secret is stored in the repository. When changing code after release, use a new immutable version tag rather than silently replacing 1.1.1.

### Security

The TrueNAS FE mount is read-only. No ports are published on the host. A dedicated internal Docker network connects the MCP service and tunnel client; only the tunnel client reaches the external OpenAI tunnel. Indexed text and page annotations remain on NAS in the mounted SQLite volume. Requests to the MCP plugin share selected content with ChatGPT. Restrict access to your ChatGPT account and tunnel credentials.


## v1.1.1 corrections

- Graph-paper occupancy detection compares pages against a blank reference learned only after two reference pages agree. Uncertain pages are **kept**.
- The existing SQLite notebook rows are automatically reclassified once on upgrade without deleting page labels or source files.
- Exercise search verifies a numbered **VAJA/NALOGA** heading; a subpart such as `1.1(b)` must be inside that exercise block. Numeric mentions alone no longer count.
- Document resolution requires a title/path match; kind or page count alone cannot produce an unrelated result.
- On first startup, `index_status` may show indexing in progress. Wait until it finishes before testing blank-page counts.


## v1.2.0 — spremljanje dejanskega znanja in učnega zaostajanja v ChatGPT

Obstoječa e.FE mapa ostane **read-only**. Osebne učne ugotovitve niso
vsebine profesorjevih PDF-jev, niso ChatGPT Memory in niso ugibanja na
podlagi časa odpiranja datoteke. Zapisujejo se v povsem ločeno datoteko
\`/mnt/tank/apps/fe-mcp/index/study-tracker.sqlite3\` (v vsebniku
\`/var/lib/fe-index/study-tracker.sqlite3\`). Obstoječi indeks
\`fe-index.sqlite3\` in ročni Samsung Notes se ne spreminjajo.

### ChatGPT MCP orodja

- **\`record_learning_attempt\`**: avtomatsko zabeleži dejansko opaženo
  reševanje naloge. Izid mora biti \`incorrect\`, \`guided\`,
  \`independent_with_difficulty\` ali \`independent\`. Shrani kratko
  dokazilo, konkretne težave, oznako naloge in čas na strežniku.
  \`assessment=practice\` (navadna vaja), \`delayed_recall\`
  (nov samostojen preizkus po časovnem razmiku) ali \`self_report\`
  (izjava učenca, **ni dokaz uspešno rešene naloge**).
- **\`get_knowledge_state\`**: datum zadnje vaje, trenutna ocena na
  podlagi dokazov, problematična področja, zapadla ponovitev. Izrecno
  pove, ali je šlo za en uspeh, več uspehov istega dne, samostojni
  preizkus na **drugi** nalogi čez vsaj 1 dan ali preverjanje po vsaj
  7 dneh. Niti preizkus po 7 dneh še ne pomeni trajnega znanja.
- **\`get_learning_history\`**: časovnica vaj in dokazi, tudi
  razveljavljeni napačni samodejni vnosi.
- **\`void_learning_attempt\`**: popravi napačno avtomatsko oceno z
  revizijsko sledjo.
- **\`get_due_reviews\`**: konservativen seznam ponovitev; pri enkratni
  samostojni rešitvi čez 1–2 dni, pri reševanju s pomočjo ali napakah
  prej, nato razmiki rastejo šele z novimi dokazi.
- **\`record_lesson_progress\`** in **\`get_course_progress\`**:
  razdelita potrjeno izvedene lekcije od načrtovanih predavanj in
  lastnega napredka. **Objavljen PDF ni dokaz izvedenega predavanja**,
  datum spremembe datoteke pa ni dokaz učenja.
- **\`get_curriculum_dashboard\`**: dokazno zasnovan pregled prvega semestra (Matematika I, Mehanika in toplota, Programiranje I in Osnove elektrotehnike I). Ločeno prikaže zadnjo potrjeno obravnavano snov, zadnjo zaključeno učno enoto, odprte evidentirane sklope in samostojno preverjeno znanje. Pri manjkajočih podatkih vrne `null`, ne ocene odstotkov. Podaja tudi stanje lokalne sinhronizacije Moodle iz `Spletna-ucilnica/STANJE.txt`. Brez argumentov izpiše štiri predmete, s parametrom `subject='04_ELE'` pa izbran predmet. Gre samo za zabeleženo snov, ne celoten predmetnik.
- **\`get_study_plan\`**: pripravi predlog učenja iz zapadlih ponovitev
  in dejansko potrjenega zaostanka. Če še ni vnesenih podatkov o
  izvedenih predavanjih, tega odkrito pove, ne izmisli si zaostanka.

### Samodejni vnosi v klepetu — pomembne omejitve

MCP opis strežnika usmerja ChatGPT, da med **dejanskim
reševanjem** samodejno zapiše opaženo uspešnost, brez dodatnih obrazcev.
Za pravilno rešitev po namigu uporabi \`guided\`, za samostojen poskus
\`independent\`. Model ne sme pripisati uspeha, če je odgovor podal sam,
če je učenec le prebral razlago ali pogledal profesorjevo datoteko.

**Samodejnost je odvisna od tega, ali ChatGPT v posameznem pogovoru
dejansko pokliče MCP orodje.** Sam strežnik ne vidi vseh pogovorov,
ne posluša besedila klepetov in ne more samodejno rekonstruirati
preteklih vaj. Med učenjem je smiselno preveriti, ali je bil zapis
dejansko uspešno izveden, še posebej ob prvih preizkusih.

Za dokaz obdržanega znanja je potrebna **druga naloga in
neodvisna ponovitev čez čas**, ne enkrat rešena naloga in ne
subjektivna samoocena. Hevristični intervali za ponavljanje niso
znanstveno natančna verjetnost pomnjenja.

### Namestitev in varnost

1. V TrueNAS Apps nastavi samo sliko strežnika FE Gradiva na
   \`ghcr.io/lukacek/fe-chatgpt:1.2.0\`.
2. Ohraniti moraš **isti** že obstoječi RW mount:
   \`/mnt/tank/apps/fe-mcp/index:/var/lib/fe-index:rw\`.
   Po želji nastavi \`FE_STUDY_DB=/var/lib/fe-index/study-tracker.sqlite3\`.
3. Ne spreminjaj tunela, ID-ja tunela, secret mounta in RO mounta FE.
4. Po uspešnem zagonu v ChatGPT osveži plugin **FE Gradiva**,
   preveri \`server_info.version\` in testno pokliči \`get_knowledge_state\`.
5. Če želiš povrnitev na 1.1.1, lahko aplikacijo vrneš brez brisanja baze;
   podatki v ločenem study-tracker.sqlite3 ostanejo shranjeni.

Noben osebni zapis učnega napredka ne sme končati v javnem GitHub
repozitoriju ali v Syncthingovi FE mapi. Uporabi pravice mape in
poskrbi za redno varnostno kopiranje \`/mnt/tank/apps/fe-mcp/index\`.


## v1.2.1 — obravnava napačnih/neobstoječih poti brez MCP napak

- Tooli \`list_files\`, \`file_info\`, \`read_document\`, \`populated_pages\`
  in \`annotate_page\` za pričakovane napake poti, tipa datoteke ali
  strani vrnejo **strukturiran rezultat** z \`ok: false\`, \`error\`,
  \`message\` in \`path\` namesto izjeme MCP \`INVALID_ARGUMENT\`.
- \`list_files\` ohrani svoj seznam kot izhod: ob napaki vsebuje **en
  objekt napake**; prazna obstoječa mapa še vedno vrne \`[]\`.
- Napaka \`not_found\` ne pomeni nedelovanja MCP ali indeksa;
  preveri obstoječo pot z \`list_files\` nadrejene mape.
- \`recent_files\` in rekurzivni \`list_files\` med istočasnim delovanjem
  Syncthing/Moodle Sync preskočita datoteko, ki je izginila med pregledom.
- Izpisi napak ne vključujejo notranjih poti, piškotkov ali izvirnih
  sporočil neznanih izjem. Resnične programske/SQLite napake se ne skrijejo.
- Varnostne omejitve za \`../\`, simbolne povezave in nedovoljene tipe
  datotek ostanejo nespremenjene.
- Slika: \`ghcr.io/lukacek/fe-chatgpt:1.2.1\`; ohrani oba volumna in
  obstoječo konfiguracijo \`tunnel-client\`.

## v1.2.2 — razumljive napake pri beleženju znanja

- Pri `record_learning_attempt`, `record_lesson_progress` in
  `void_learning_attempt` pričakovano napačni vhodni podatki vrnejo
  `{"ok": false, "recorded": false, "error": "...", "message": "..."}`,
  ne več nejasnega `Error executing tool ...`.
- Pojasni nedovoljen `outcome`/`assessment`, neobstoječ `source_path`
  (za naloge iz klepeta ga pusti praznega) ter ponovno uporabo
  `attempt_id` z drugačno vsebino. Ne izpiše zasebnih poti ali evidence.
- Ne spremeni pravil ocenjevanja ali že zabeleženih poskusov; napake
  SQLite in drugi nepričakovani programski problemi ostanejo vidne.
- Ohranjen je popravek v1.2.1 za napačne/neobstoječe poti pri branju.
- Docker slika: `ghcr.io/lukacek/fe-chatgpt:1.2.2`. Nadgradi le
  oznako slike strežnika, ohrani oba volumna in isto tunelsko povezavo.


## v1.3.0 — pripravljenost na kolokvije in izpite po predmetih

Nova MCP-orodja hranijo podatke v **istem ločenem** \`study-tracker.sqlite3\`;
ne spreminjajo datotek FE, Samsung Notes, obstoječih učnih poskusov,
ocene znanja, rokov na Moodlu ali \`fe-index.sqlite3\`.

- \`set_exam_assessment(subject,name,kind,scheduled_for,topics,source_kind,evidence,clear_date)\`:
  ustvari ali posodobi posamezen \`kolokvij\` ali \`izpit\`. Obseg
  \`topics\` je izrecno potrjen nabor **točnih imen tem**, kakršna uporablja
  \`record_learning_attempt\` (npr. \`01_MAT\` + »Limite: ...«).
  Roka ne nastavi iz datuma naložene datoteke. Pri potrjeni vsebini/roku sta
  obvezna \`source_kind=user_confirmed|official_material\` in kratko
  \`evidence\`. Neznan obseg je dovoljen (prazna lista).
  Kasnejši klic brez \`topics\` in brez datuma obstoječih podatkov ne izbriše.
  \`topics=[]\` izrecno izbriše obseg, \`clear_date=true\` odstrani datum.
- \`get_exam_readiness(subject,kind,limit)\` poda stanje **vseh vnesenih**
  kolokvijev in izpitov (ločeno po predmetu), dneve do potrjenega roka,
  število nepregledanih, šibkih, prvič samostojno rešenih, ponovno preverjenih
  po 1 dnevu ter potrjenih na drugi nalogi po 7 dneh.
- \`independent_coverage_pct\`, \`delayed_recall_coverage_pct\` in
  \`week_later_coverage_pct\` merijo izključno delež navedenih izpitnih tem
  z opaženimi dokazi. **To ni napoved ocene, pripravljenosti ali verjetnosti
  uspeha na izpitu.** Če obseg še ni znan, so odstotki \`null\` in
  \`readiness=scope_unknown\`.
- \`unconfigured_subjects\` prikaže tudi kode map predmetov iz
  \`FE/1-semester\` (npr. \`01_MAT\`, \`02_FIZ_MiT\`, \`03_PROG\`,
  \`04_ELE\`), ki še nimajo registriranih kolokvijev/izpitov.
  Imena, obsegi in termini se ne izmišljajo.
- Novi samostojni poskusi in poznejše preverjanje samodejno spremenijo
  poročilo pripravljenosti. Napačen odgovor ali razveljavljen zapis takoj
  zmanjša pokritost; samoporočilo in rešitev z namigom ne štejeta kot uspeh.
- Posodobi le FE strežniško Docker sliko
  \`ghcr.io/lukacek/fe-chatgpt:1.3.0\`; ohrani obstoječo mapo
  \`/mnt/tank/apps/fe-mcp/index\`, FE read-only mount in tunnel client.
  V ChatGPT osveži povezavo FE Gradiva, da odkrije novi dve orodji.
- Če so bili dnevi, datumi ali obseg napačno registrirani, jih popravi
  preko \`set_exam_assessment\` z dokazi; preteklih učnih poskusov se ne
  briše. Predloge predmetov lahko po uspešnem deployu dodaš ročno.

Primer po tem, ko je obseg dejansko potrjen:

\`\`\`json
{
  "subject": "01_MAT",
  "name": "1. kolokvij",
  "kind": "kolokvij",
  "topics": ["Limite: neposredno vstavljanje v zvezno funkcijo"],
  "source_kind": "user_confirmed",
  "evidence": "Uporabnik je izrecno potrdil, da je to tema kolokvija."
}
\`\`\`

## v1.3.1 — enotna identiteta predmetov in ohranjena učna evidenca

- Funkcije za znanje, zgodovino, ponavljanje, lekcije, učne načrte, izpite
  in pregled predmetov uporabljajo **isti ključ predmeta**.
  `Matematika I` in `01_MAT` ter `Elektrotehnika I` in `04_ELE`
  so enakovredna imena. Velja tudi za znane različice imen fizike in
  Programiranja I, nikakor pa ne za Programiranje II.
- Ob prvem zagonu se stari zapisi z različnimi oznakami predmetov uskladijo
  v zasebni bazi `study-tracker.sqlite3`. Pri podvojenem zapisu iste
  teme se ohranijo vsi poskusi, ID-ji poskusov, časovni podatki in
  razveljavitve. Prvotne spremenjene vrstice so arhivirane v
  `subject_alias_migration_archive` znotraj **zasebne** baze.
- Pri podvojeni lekciji se obdrži najvišja zabeležena stopnja učenja,
  pri dveh dokazno določenih obsegih istega preverjanja pa unija tem.
  Izvirni podatki ob konfliktu ostanejo v migracijskem arhivu.
- **Pred nadgradnjo** ustavi strežnik in varnostno kopiraj
  `/mnt/tank/apps/fe-mcp/index`, vključno s podatkovno bazo in
  morebitnima datotekama `-wal` in `-shm`. Pri vračanju na starejšo
  aplikacijo obdrži varnostno kopijo.
- Slika nove strežniške izdaje:
  `ghcr.io/lukacek/fe-chatgpt:1.3.1`. FE mount ostane read-only;
  obstoječi tunel in Syncthing se ne spreminjata.
- Podobno poimenovanih **učnih tem** ne združujemo samodejno. Novo
  orodje `link_equivalent_topics` ju združi **samo ob izrecni potrditvi
  ali preverjenem dokazilu**, da gre za isti koncept. Poskusi, ID-ji,
  razveljavitve in izvirni izpitni obsegi se ohranijo; povezava deluje
  tudi pri nadaljnjem beleženju pod starim imenom. Revizija je v zasebni
  tabeli `topic_merge_audit`.

### Opt-in generated study PDFs

With 1.4.2, set `FE_GENERATED_PDF_UPLOADS: '1'` and mount your FE folder
at `/data/FE:rw`. No additional mount is needed. The first upload creates
`Ustvarjeni-PDF-ji/<course>` inside FE. Keep the container's `read_only: true`
setting; it does not make an explicitly writable bind mount read-only.
The NAS must also grant the container process permission to write there.

The upload tool only adds validated PDFs to that fixed folder. However, the
writable FE bind grants the container filesystem access to other FE files
as host permissions allow. For filesystem isolation, keep FE read-only and
use [the optional dedicated output mount](deploy/generated-pdf-uploads.example.yaml).
Existing dedicated mounts continue to work.

The service creates the selected course folder as needed, for example
`Ustvarjeni-PDF-ji/01_MAT/`. The four current course identifiers are supported.
The upload tool does not write outside this directory.
A configured shared mount must resolve to that exact FE directory; a mismatched
mount or symlink is rejected. Existing subject-specific mounts from 1.4.0
remain supported if the shared mount is not configured. No files are moved.

After deployment, refresh the FE Gradiva connection. `save_study_pdf` accepts
the real, user-approved generated PDF bytes as standard Base64 (max 2 MiB,
20 pages), not a URL, file path, or Library identifier. Retries with identical
content return the existing file. If the client cannot transfer those bytes,
keep providing a chat attachment rather than claiming the write succeeded.

Disable by removing the opt-in environment variable. To restore filesystem
isolation, change the FE bind back to read-only and remove any unused write mount.
Existing generated files remain accessible in the read-only FE view.
