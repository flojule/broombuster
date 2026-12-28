# Requirements

Need: a driver knows, at a glance, when their street is swept, and moves the car in time.
A change that conflicts with this document needs the owner's approval and an update here first.
Every requirement is open to challenge: propose a change when one no longer earns its place.

Each row is one requirement. IDs are never reused. Verify: T test (automated), I inspection,
D demonstration, M measurement. Priority: Must unless marked Should.

## 1. Glossary

| Term | Definition |
|---|---|
| Region | A covered city or county; its time zone is the region clock. |
| Side | One curb of a street block. |
| Today | A side of the street is swept on the current region-clock day. |
| Tomorrow | A side is swept on the next region-clock day, and not today. |
| Clear | No side is swept today or tomorrow. |
| Clear until | A Clear side's next sweep (day, time). |
| No sweeping | No side of the street is ever swept. |
| No data | No sweep day is known: the street is not covered, its day is not published, the data's dates have expired, or its code can't be read. |
| Tonight | A Tomorrow sweep that starts at midnight. |
| Car's side | The side the user set for a car; both sides until set. |
| Sweeping now | A sweep on the car's side is in progress. |
| Move by | Start time of the next sweep on the car's side, on a Today or Tomorrow day. |
| Target | The point on the map whose street the app shows. |
| Visitor | One browser on one network during one day, signed in or not. |
| Refused request | One answered with a 4xx status: not found, not allowed, malformed or too many. |

## 2. Scope

| ID | Requirement | Verify |
|---|---|---|
| S1 | The main user is a driver using a phone one-handed, outdoors. | I |
| S2 | The app shall run in the browser on iPhone (Safari, iOS 16.2+) and Android (Chrome 111+), with no app store install. | D |
| S3 | The app shall be installable to the phone's home screen. | D |
| S4 | The app shall run on desktop browsers. (Should) | D |
| S5 | Coverage is the regions listed in the [data sources](../data/README.md#sources). | I |
| S6 | Language: US English. | I |
| S7 | Out of scope: native apps, other languages, ticket payment. | I |
| S8 | A place is added when it tickets cars on sweeping days, also when its data has no hours. | I |

## 3. Functions

| ID | Requirement | Verify |
|---|---|---|
| F1 | The map shall show each street in view as Today, Tomorrow, Clear or No sweeping, and draw no line for No data; from neighborhood zoom, each side on its own. | T |
| F2 | The user shall pick a street by moving the map, without tapping it. | D |
| F3 | For the street at the target, the app shall show, per side, the time of a Today or Tomorrow sweep or Clear until (day, time); one tap adds the posted schedule and the next 7 days. | T |
| F4 | The app shall show the parking rules at the target (permit area, time limit) where the data exists. (Should) | D |
| F5 | The user shall find an address and move the map there. | D |
| F6 | Sweeping is always shown; the user shall show or hide each other layer: closures, permit areas, meters, EV (electric vehicle) charging, farmers markets. | D |
| F7 | The user shall save a car or a home at their GPS (Global Positioning System) position or at the target; with a car saved, parking again moves it, with Undo. | D |
| F8 | When the user saves a location, they may move it first; it is saved only on their confirmation. | T |
| F9 | A car's side is set only by the user, as they save its position or later, never inferred; a new position clears the old side. | D |
| F10 | The user shall rename, move and delete a saved car or home. | D |
| F11 | For a saved car, the app shall show Sweeping now, Move by (time), Tonight, Tomorrow, Clear until (day, time) or No data. | T |
| F12 | The app shall show a calendar of sweep days for saved cars and homes, at least 12 months ahead, and those of the street at the target, per side. | T |
| F13 | The user shall subscribe to sweep and trash days, 12 months ahead, in an external calendar app. | D |
| F14 | Where the user signs in, saved cars and homes shall sync across their devices. (Should) | D |
| F16 | Without a network, the app shall work with the last loaded data and show when it was loaded. | T |
| F17 | Outside coverage, the app shall say so. | T |
| F18 | The user shall choose a light, dark or system theme. | D |
| F19 | The app shall show data sources and map attribution. | I |
| F20 | For a saved home, the app shall show its trash pickup days where the city publishes them. | D |
| F22 | A signed-in user shall share their saved cars and homes with people they invite. (Should) | D |
| F23 | A signed-in user shall get a notification on their phone before each sweep of the account's cars and each trash pickup at its homes (iPhone: iOS 16.4+, home-screen app); tapping it opens that car or home. (Should) | T |
| F24 | Each signed-in user shall pick when notifications come: for cars, the evening before (6–10 PM or off) and before the sweep (30 min, 1 h, 2 h or off; all-day sweeps: 6 AM); for homes, the evening before (6–10 PM or off). Defaults: 8 PM, 1 h, 7 PM. (Should) | T |
| F26 | The map shall show buildings in 3D, tilted, with house numbers zoomed in; the user shall switch to a flat 2D map, and the app keeps the choice. | D |
| F27 | The user shall turn the map and turn it back to north. | D |
| F28 | Zoomed in, each side shall show its sign's days and times as plain text beside its curb. | D |
| F29 | A curb shall be one color: red Today, amber Tomorrow, else a light color that differs between the two sides; the calendar's bars tell the sides apart by the same hues. | D |
| F30 | For saved cars and homes, the app shall show weather alerts that change where to park (Red Flag, snow, flood). (Should) | D |
| F31 | Zoomed out past the streets, the map shall name the covered cities, the ones with the most covered streets first, and shade the area of their covered streets; tapping a name, or picking it from a list shown on keyboard or screen-reader focus, zooms to that city. | D |

## 4. UI/UX rules

| ID | Requirement | Verify |
|---|---|---|
| U1 | Visible labels shall be 3 words or fewer, with no sentences; exceptions: the answer per side (F3), confirmation of a destructive action, an error message of one sentence, data attribution, Apple's "Add to Home Screen". | I |
| U2 | Screen-reader-only labels may be longer than U1. | I |
| U3 | No tips, onboarding text or always-visible legend; the legend opens on demand. | I |
| U4 | Reading the street at the map center: 0 taps. | D |
| U5 | Saving a car at the GPS position, from the app open on the map: 2 taps or fewer, plus any optional adjustment. | D |
| U6 | Nothing saved changes without a user action. | T |
| U7 | Meaning is never carried by color alone; a word, icon or line style (width, dash) goes with it. | I |
| U8 | No panel or label covers the target while the sheet is at its lower height. | D |
| U9 | Accessibility: WCAG (Web Content Accessibility Guidelines) 2.2 level AA. | T, I |
| U10 | Usable with VoiceOver (iPhone) and TalkBack (Android). | D |
| U11 | Light and dark themes each meet U9. | T |
| U12 | Times shown in the region clock, US formats ("9AM", "Mon"); weeks start Sunday. | T |
| U13 | One term per concept, as in the glossary. | I |
| U14 | Every visible UI element traces to a row in section 3 or 4. | I |
| U15 | The target is always visible on the map. | D |
| U16 | The user shall switch panels from glass to solid. | D |

## 5. Data

| ID | Requirement | Verify |
|---|---|---|
| D1 | Schedules come from official city or contractor data, with each region's holidays applied. | I |
| D2 | Oakland, San Francisco, Berkeley and Alameda sweeping and parking data: Street View mismatch rate at most 5 % at the 95 % upper bound, per city ([validation](validation.md)). | M |
| D3 | A street with no known sweep day is No data, never Clear. Where a source names several days or weeks without saying which apply, all of them count, on both sides; without hours, the whole day counts. | T |
| D4 | A failed live source (closures, alerts) is shown as nothing known, never as an error. | T |
| D5 | A region's data is rebuilt within 30 days of a change in its source. (Should; proposed) | I |
| D6 | Every other region is listed as unvalidated in the [data sources](../data/README.md#sources). | I |

## 6. Performance

Proposed: Core Web Vitals "good" thresholds (web.dev), 75th percentile, Lighthouse mobile
profile (150 ms round trip, 1.6 Mbit/s, 4x CPU slowdown). Not yet measured.

| ID | Requirement | Verify |
|---|---|---|
| P1 | LCP (Largest Contentful Paint) ≤ 2.5 s on first load. | M |
| P2 | INP (Interaction to Next Paint) ≤ 200 ms, map panning included. | M |
| P3 | CLS (Cumulative Layout Shift) ≤ 0.1. | M |
| P4 | Street lookup at the target: server time p95 ≤ 100 ms. | M |
| P5 | Service back after a restart in ≤ 10 s. | M |
| P6 | Availability: best effort; no uptime target. | I |

## 7. Privacy and security

| ID | Requirement | Verify |
|---|---|---|
| O1 | No email, password or advertising; usage is measured only on the project's own server, never by a third party. | I |
| O2 | A location or address goes to the server only for a function the user invokes (check a street, find an address, a home's trash days, sync, weather alerts; those send the position rounded to about 1 km). | I |
| O3 | Third parties get only what a function needs (map area for tiles, address or point for geocoding), never a user identifier. | I |
| O4 | The user can delete their account and its data. | T |
| O5 | All traffic uses HTTPS; the server is not reachable directly from the internet. | T |
| O6 | The server shall log each request it answers: time, visitor, signed in or not, kind of device or program name, country, linking site, region, path, result. | T |
| O7 | The request log shall identify no person: no position, address, name, account, secret link or IP (Internet Protocol) address. | T |
| O8 | A visitor's ID shall be a hash whose key is kept in memory only and replaced every day; a refused request shall keep its network (IPv4 /24, IPv6 /48). | T |
| O9 | The request log shall be deleted after 90 days. | T |
| O10 | A report shall tell people from bots and probers, and show what people use, where they come from, and what is probed from which network. | T |
| O11 | The server shall limit each client's request rate, and refuse for 1 min a client that asks for more than 20 missing pages in 1 min. | T |

## 8. Locked design decisions

| ID | Decision | Why |
|---|---|---|
| L1 | Web app (PWA, Progressive Web App), not native. | One codebase, no app store (S2, S3). |
| L2 | A fixed target at the map center picks the street. | One-handed, no precise tap (F2). |
| L3 | Phone: street card top left, up to one column of map controls top right (search first; its field covers the card); one floating bottom capsule (car, Park here, menu), the menu opening a sheet with Calendar, Saved and Settings. Desktop: left panel. | Every action within thumb reach (S1); map stays visible (U8). |
| L4 | Legend lives in the Layers menu. | U3. |
| L5 | Sign-in by passkey only. | O1. |
| L6 | Calendar subscription by ICS (iCalendar) feed. | Works with every calendar app (F13). |
| L7 | Server on a Raspberry Pi behind a Cloudflare tunnel. | O5 at no hosting cost. |
| L8 | Basemap: OpenFreeMap vector tiles drawn by MapLibre; 3D from their building heights. | Free, open source, no added third party (O1, O3). |
