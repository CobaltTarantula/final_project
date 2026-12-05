# Final Report

## Project summary
My project is a locally run program that functions as a Google Translate analog for my original language: Faeric. It supports both English-Faeric and Faeric-English translation. Additionally, it has a dictionary of defined words, pages for letter and number definitions, and a history of recent translations. The conjugation rules are also stated on a page. When the user tries to translate a word not defined, the app gives some generated suggestions using French, Spanish, and Latin as source languages.

## Diagrams

### Entity-relationship diagram

The app stores its data in a local SQLite database. Translation history references the `languages` table for its source and target language. The other tables have no foreign-key relationships. The local schema does not include accounts or per-user history ownership.

```mermaid
erDiagram
    languages {
        string code PK
        string name
    }
    app_metadata {
        string key PK
        string value
    }
    lexicon_entries {
        integer id PK
        string english
        string faeric
        string english_norm "indexed"
        string faeric_norm "indexed"
        string part_of_speech
        string notes
        string pronunciation
        string created_at
    }
    language_rules {
        integer id PK
        string kind
        string name
        string source_suffix
        string target_suffix
        string tense
        string prefix
        string suffix
        string description
        boolean enabled
    }
    translation_history {
        integer id PK
        string source_language FK
        string target_language FK
        string original_text
        string translated_text
        string pronunciation_text
        string unknown_words
        string created_at
    }
    donor_translation_cache {
        string english_norm PK
        string language PK
        string translation
    }

    languages ||--o{ translation_history : "source language"
    languages ||--o{ translation_history : "target language"
```

The lexicon has a unique index on `(english_norm, faeric_norm)`, allowing multiple Faeric equivalents for an English word (and vice versa) while preventing duplicate normalized pairs. `donor_translation_cache.language` stores Spanish, French, or Latin codes and is not a foreign key to `languages`.

### System design diagram

Flask serves the browser interface and static assets. Python handles translation, grammar, and suggestions. SQLite stores the lexicon, configurable rules, history, and cached donor translations. MyMemory is queried for donor-word candidates when an English word is missing from the lexicon. Speech playback runs in the browser using the locally served eSpeak NG WebAssembly files.

```mermaid
flowchart LR
    User([User])

    subgraph Browser["Browser"]
        UI["Jinja-rendered pages<br/>Translate · Dictionary · Rules · Runes · Numbers · History"]
        Speech["eSpeak NG WebAssembly<br/>speech playback"]
    end

    subgraph Flask["Flask application · app.py"]
        Routes["Routes and input validation"]
        Translate["Translation pipeline<br/>tokenization · lookup · grammar · transliteration"]
        Suggestions["Unknown-word suggestion logic"]
        CRUD["Dictionary, rules, and history<br/>forms and CSV import/export"]
        Startup["Database initialization and migration"]
    end

    subgraph LocalFiles["Local project files"]
        DB[("SQLite<br/>instance/faeric.sqlite3")]
        Code["Python constants<br/>starter lexicon · rune data · grammar logic"]
        Assets["static/<br/>CSS · custom rune font · eSpeak NG files"]
        Templates["templates/<br/>Jinja HTML pages"]
    end

    DonorAPI["MyMemory Translation API<br/>Spanish · French · Latin"]

    User <--> UI
    UI -->|"HTTP requests and form submissions"| Routes
    Routes -->|"rendered HTML"| UI
    Routes --> Translate
    Routes --> CRUD
    Translate <-->|"look up entries and rules;<br/>save completed translation"| DB
    CRUD <-->|"read and update app data;<br/>stream or import CSV"| DB
    Startup -->|"create or migrate schema;<br/>seed initial data once"| DB
    Code --> Translate
    Code --> Startup
    Suggestions -->|"fetch candidate words when needed"| DonorAPI
    DonorAPI --> Suggestions
    Suggestions <-->|"read and cache donor results"| DB
    Routes -->|"serve page templates"| Templates
    Routes -->|"serve CSS, font, and speech files"| Assets
    Assets -->|"download font and speech runtime"| Browser
    UI -->|"Faeric pronunciation text"| Speech
    Speech -->|"audio"| User
```

## Demo video or GIF
<video controls width="720" preload="metadata">
  <source src="demo.mp4" type="video/mp4">
  Your Markdown viewer does not support embedded video. [Open the demo video](demo.mp4).
</video>

[Open or download the demo video](demo.mp4).

## What did you learn?
1. Flask was new to me as an option to run local apps.
2. I learned a lot about managing the scale of a project. I focused on the local functionality of the app before trying to host it online, and I did't even get to that step by the time I reached the hours I was going for.
3. I learned a little about the GNU GENERAL PUBLIC LICENSE and was able to use it for free text to voice software.

## Does your project integrate with AI? If yes, describe.
No.

## How did you use AI to build your project?
I prompted Codex to build the app, using the language rules I had already created and the custom font in the sources folder. As I prompted Codex, I ran into holes in the language, so I used the features of the app to add rules, and added more depth to Faeric.

## Why this project is interesting to you
I will use this for my personal DND sessions, as a way to try to speed up word generation and have a reliable way to store information about my original language. I was very excited to work on a project that I will be able to use in my day-to-day life.

## Explanation of failover strategy, scaling, performance, authentication, concurrency (if applicable)

### Failover strategy
The local SQLite database is the source of truth for dictionary edits, rules, and translation history. The app does not currently replicate the database or make automatic backups, so a lost or corrupted database file could lose user data. I can export dictionary changes and translation history as CSV, but those exports do not include every database table or replace a full database backup. A full backup should copy the SQLite file while the app is stopped or use SQLite's backup API. If the MyMemory service or internet connection is unavailable, normal translation from the local lexicon still works; suggestions for unknown words may be unavailable until the service responds again.

### Scaling and performance
The lexicon is designed for a large local vocabulary: normalized English and Faeric forms are indexed, and the exact normalized pair has a unique index. Translation looks up words in batches instead of issuing one query per token. The dictionary displays a page of entries at a time, history displays the latest 100 records, and CSV exports stream rows to avoid loading the entire export into memory. These choices help with a large lexicon, but the app currently uses one local SQLite file and is intended for local use. SQLite allows concurrent reads but serializes writes, so a busy online service or many simultaneous edits would need a shared production database and additional operational monitoring.

### Authentication
The current app has no login, account table, or per-user data ownership. Anyone using the same app instance shares its dictionary, rules, and history. This is acceptable for the current local project but does not provide private histories or user-specific permissions. An online version would need authentication and server-side authorization before it could safely provide personal histories or restrict dictionary edits to an administrator.

### Concurrency
Flask opens a database connection for each request and closes it when the request ends. CSV imports use a database transaction, and CSV exports stream from a dedicated connection. SQLite handles concurrent reads, but simultaneous writes can wait on one another because only one writer can commit at a time. Unknown-word suggestions also request Spanish, French, and Latin candidates in parallel; those external requests have a timeout, and failures do not prevent local lexicon translation. The current setup is suitable for a small local workload, not a high-traffic multi-user service.
