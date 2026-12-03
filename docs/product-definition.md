# Costume Constructor: product definition

**What it is.** Costume Constructor is a shared wardrobe for a theatre or cosplay group.
The wardrobe keeps a catalogue of every costume piece it owns: tops, bottoms, shoes and
hats, with colour, size and a photo. Designers combine pieces from that catalogue into
named outfits for a show or an event. The question "what is Hamlet wearing in act 2, and
do we own it in his size?" then has one answer that everybody can see, instead of
several spreadsheets and photos in a group chat.

**Who uses it.**
- *Wardrobe managers (admin role):* keep the catalogue up to date and manage accounts.
  They can see and reassign every outfit.
- *Costume designers (designer role, the default at sign-up):* build and edit their own
  outfits from catalogue pieces.
- *Directors and cast (guest role, set by an admin):* browse the catalogue and outfits
  without changing anything.

**Core entities.**

| Entity | What it holds | Where it lives |
|---|---|---|
| User | Username, bcrypt password hash, role, session version | PostgreSQL `users` |
| Clothing item | Name, category, colour, size, description, image URL | PostgreSQL `clothes` |
| Outfit | Name, description, owner | PostgreSQL `outfits` |
| Outfit item | Which clothing item belongs to which outfit (each piece only once) | PostgreSQL `outfit_items` |
| Rate-limit counter | Sign-in and sign-up attempts per address, so limits hold across replicas | PostgreSQL `rate_limits` |

**What breaks if it is down for an hour.** It hurts most during the week before a
premiere, when fittings run back to back.
- A dresser cannot look up which pieces make up an actor's outfit, so the fitting
  either waits or uses the wrong shoes or size.
- Designers cannot record changes agreed during the fitting. Those changes end up on
  paper and are often lost.
- Two designers may plan the same jacket for two characters on stage at the same time.
  The shared catalogue exists to make that visible.

An hour on an ordinary day is an annoyance; an hour during a dress rehearsal stops work
for a room full of people. That is why the app runs as several identical replicas in two
availability zones. The state lives only in PostgreSQL and the signed session cookie,
so any replica can serve any request. Losing a server must not sign anybody out or lose
an edit.

**What is implemented.**
1. Catalogue: browse for everyone; create, edit and delete for admins.
2. Outfits: create, edit and delete; owners and admins only.
3. Accounts: sign-up, sign-in, sign-out (which ends every session of the account), and
   user management with roles. The last admin cannot be removed.
4. Operations endpoints:
   - `GET /healthz`: is the process alive. Used by the ALB and the Kubernetes liveness
     probe.
   - `GET /readyz`: is the database reachable and the schema current. Used by the
     Kubernetes readiness probe.
   - `GET /status`: a live view of which replica answers each request. Used in the
     failover demo.

Out of scope: image upload (items store an image URL), stock tracking and loans.

**Origin.** The application began as my final project for the Python course (2025).
For this course I reviewed and hardened it: CSRF, rate limits, session revocation,
Alembic migrations, and health and readiness endpoints. I also built everything around
it: the container image, CI/CD, Terraform on AWS, Kubernetes manifests, the failover
drills and the runbook.
