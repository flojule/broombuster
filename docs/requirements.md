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
| Target | The point at the map's center; its street is the one the app shows. |
| Today | A sweep is on, still to come today, or starts within 6 h. |
| Tonight | Said of a sweep that starts at midnight, or after it within 6 h. |
| Tomorrow | The next sweep is on the next day, more than 6 h from now. |
| Clear | The next sweep is later than Tomorrow; "Clear until" gives its day and time. |
| No sweeping | Never swept, or not until next season ("Season over"). |
| No data | No sweep day is known: street not covered, day not published, dates expired or code unreadable. |

## 2. Scope

| ID | Requirement | Verify |
|---|---|---|
| S1 | The main user is a driver using a phone one-handed, outdoors. | I |
| S2 | The app shall run in the browser on iPhone (Safari, iOS 16.2+), Android (Chrome 111+) and desktop. | D |
| S3 | The app shall be installable to the phone's home screen. | D |
| S5 | The [data sources](../data/README.md#sources) list every covered place, and which regions are not validated. | I |
| S7 | Out of scope: native apps, languages other than US English, ticket payment. | I |
| S8 | A place is added when it tickets cars on sweeping days, also when its data has no hours. | I |

## 3. Functions

| ID | Requirement | Verify |
|---|---|---|
| F1 | The map shall color streets red Today, amber Tomorrow, light Clear and gray No sweeping, with no line for No data; from neighborhood zoom, each side on its own, the two Clear sides in different colors. | T |
| F2 | The user shall pick a street by moving the map, without a tap. | D |
| F3 | For the target's street, the app shall show each side's state, with the time of its next sweep; one tap adds the posted schedule and the next 7 days. | T |
| F4 | The app shall show the parking rules at the target (permit area, time limit) where the data exists. (Should) | D |
| F5 | The user shall find an address and move the map there. | D |
| F6 | The user shall show or hide each layer but sweeping: closures, permit areas, meters, EV (electric vehicle) charging, farmers markets. | D |
| F7 | The user shall save a car or a home at their GPS (Global Positioning System) position or at the target, after adjusting it; parking a saved car again moves it, with Undo. | D |
| F9 | Only the user sets a car's side; until then both sides count, and a new position clears it. | D |
| F10 | The user shall rename, move and delete a saved car or home. | D |
| F11 | For a saved car, the app shall show its side's state and, when a sweep is due, the time to move by. | T |
| F12 | The app shall show a calendar, at least 12 months ahead, of sweep days for saved cars and the target's street, and of trash days for saved homes. | T |
| F13 | The user shall subscribe to sweep and trash days, 12 months ahead, in an external calendar app. | D |
| F14 | A signed-in user's saved cars and homes shall sync across their devices. (Should) | D |
| F16 | Without a network, the app shall work with the last loaded data and show when it was loaded. | T |
| F17 | Outside coverage, the app shall say so. | T |
| F18 | The user shall choose a light, dark or system theme, and glass or solid panels. | D |
| F19 | The app shall show data sources and map attribution. | I |
| F20 | For a saved home, the app shall show its trash pickup days where the city publishes them. | D |
| F22 | A signed-in user shall share their saved cars and homes with people they invite. (Should) | D |
| F23 | A signed-in user shall get a phone notification before each sweep of their cars and each trash pickup at their homes (iPhone: iOS 16.4+, home-screen app); tapping it opens that car or home. (Should) | T |
| F24 | Each signed-in user shall pick when notifications come: the evening before (cars, homes) and shortly before the sweep (cars), or never. (Should) | T |
| F26 | The user shall switch the map between 3D (tilted, with buildings) and flat 2D; the app keeps the choice. | D |
| F27 | The user shall turn the map, and turn it back to north. | D |
| F28 | Zoomed in, each side shall show its sign's days and times beside its curb. | D |
| F30 | For saved cars and homes, the app shall show weather alerts that change where to park (Red Flag, snow, flood). (Should) | D |
| F31 | Zoomed out past the streets, the map shall name the covered cities and shade their covered streets; picking a name, by touch, keyboard or screen reader, zooms to that city. | D |

## 4. UI/UX rules

| ID | Requirement | Verify |
|---|---|---|
| U1 | Visible labels shall be 3 words or fewer; exceptions: a side's state (F3), confirming a destructive action, a one-sentence error, attribution, Apple's "Add to Home Screen". | I |
| U3 | No tips or onboarding; the legend opens on demand. | I |
| U5 | Saving a car at the GPS position, from the app open on the map: 2 taps or fewer, plus any optional adjustment. | D |
| U6 | Nothing saved changes without a user action. | T |
| U7 | Meaning is never carried by color alone; a word, icon or line style (width, dash) goes with it. | I |
| U8 | The target is always visible; no panel or label covers it while the sheet is at its lower height. | D |
| U9 | Accessibility: WCAG (Web Content Accessibility Guidelines) 2.2 level AA, in the light and dark themes. | T, I |
| U10 | Usable with VoiceOver (iPhone) and TalkBack (Android). | D |
| U12 | Times shown in the region clock, US formats ("9AM", "Mon"); weeks start Sunday. | T |
| U13 | One term per concept, as in the glossary. | I |
| U14 | Every visible UI element traces to a row in section 3 or 4. | I |

## 5. Data

| ID | Requirement | Verify |
|---|---|---|
| D1 | Schedules come from official city or contractor data, with each city's holidays applied. | I |
| D2 | Oakland, San Francisco, Berkeley and Alameda sweeping and parking data: Street View mismatch rate at most 5 % at the 95 % upper bound, per city ([validation](validation.md)). | M |
| D3 | An unknown sweep day is No data, never Clear. Of several days or weeks given without saying which apply, all count, on both sides; without hours, the whole day counts. | T |
| D4 | A failed live source (closures, alerts) is shown as nothing known, never as an error. | T |
| D5 | A region's data is rebuilt within 30 days of a change in its source. (Should) | I |

## 6. Performance

| ID | Requirement | Verify |
|---|---|---|
| P1 | Core Web Vitals (web.dev) "good" at the 75th percentile, Lighthouse mobile profile: largest paint ≤ 2.5 s, interaction ≤ 200 ms, layout shift ≤ 0.1. | M |
| P4 | Street lookup at the target: server time p95 ≤ 100 ms. | M |
| P5 | Service back after a restart in ≤ 10 s. | M |

## 7. Privacy and security

| ID | Requirement | Verify |
|---|---|---|
| O1 | No email, password, advertising or third-party usage tracking. | I |
| O2 | A location or address goes to the server only for a function the user invokes; for weather alerts, rounded to about 1 km. | I |
| O3 | Third parties get only what a function needs (map area for tiles, address or point for geocoding), never a user identifier. | I |
| O4 | The user can delete their account and its data. | T |
| O5 | All traffic uses HTTPS; the server is not reachable directly from the internet. | T |
| O6 | The server shall log each request: time, visitor, signed in or not, device kind or program name, country, linking site, region, path, result. | T |
| O7 | The request log shall identify no person: no position, address, name, account, secret link or IP (Internet Protocol) address. | T |
| O8 | A logged visitor is a hash whose key is kept in memory only and replaced every day; a refused request (4xx) also keeps its network (IPv4 /24, IPv6 /48). | T |
| O9 | The request log shall be deleted after 90 days. | T |
| O10 | A report shall tell people from bots and probers, and show what is used, from where, and what is probed. | T |
| O11 | The server shall limit each client's request rate, and refuse for 1 min a client that asks for more than 20 missing pages in 1 min. | T |

## 8. Locked design decisions

| ID | Decision | Why |
|---|---|---|
| L1 | Web app (PWA, Progressive Web App), not native. | One codebase, no app store. |
| L3 | Phone: street card and map controls at the top, one bottom capsule (car, Park here, menu), the menu opening a sheet. Desktop: left panel. | Within thumb reach (S1); map stays visible (U8). |
| L5 | Sign-in by passkey only. | O1. |
| L6 | Calendar subscription by ICS (iCalendar) feed. | Works with every calendar app (F13). |
| L7 | Server on a Raspberry Pi behind a Cloudflare tunnel. | O5 at no hosting cost. |
| L8 | Basemap: OpenFreeMap vector tiles drawn by MapLibre. | Free, open source, no user tracking (O1, O3). |
