"""The files kept aside for the final measurement. All invented.

**Don't read this file, `held_out/` or `held_out.expected.json` while tuning
rules or prompts** (README.md): a rule fitted to these measures nothing.
"""

from __future__ import annotations

from .writer import LEFT, UP, Section, Spec, Writer


def tool_library(w: Writer) -> None:
    w.heading("Tool library loans")
    w.table(
        ["Ref", "Description"],
        [
            ("TL-01", "A tool is lent for one week."),
            ("TL-02", "Power tools need a safety briefing first."),
            ("TL-03", "A deposit is held for tools worth over 100."),
            ("TL-04", "Damage is noted when the tool comes back."),
        ],
        read=(0, 1),
    )


def community_radio(w: Writer) -> None:
    w.heading("Community radio scheduling")
    w.table(
        ["Title", "What it must do", "ID"],
        [
            ("Slots", "A show is booked in half-hour slots.", "CR-REQ-01"),
            ("Clashes", "Two shows cannot hold the same slot.", "CR-REQ-02"),
            ("Cover", "A presenter can ask for cover for one show.", "CR-REQ-03"),
            ("Archive", "Recordings are kept for 90 days.", "CR-REQ-04"),
        ],
        read=(2, 1),
    )


def farm_shop(w: Writer) -> None:
    w.para("Farm shop till: what we need")
    w.table(
        None,
        [
            ("S-10", "Weighed goods are priced from the scale.", "agreed"),
            ("S-11", "A box scheme member pays no delivery fee.", "agreed"),
            ("S-12", "Egg sales are counted against the day's collection.", "to confirm"),
            ("S-13", "The till works without a network.", "agreed"),
        ],
        read=(0, 1),
    )


def ski_lift_passes(w: Writer) -> None:
    w.heading("Ski lift passes")
    w.table(
        ["#", "Req. No.", "Requirement text", "Release"],
        [
            ("1.", "LIFT0001", "A day pass is valid on every lift.", "R1"),
            ("2.", "LIFT0002", "A pass is checked at the turnstile.", "R1"),
            ("3.", "LIFT0003", "Children under six ride free.", "R1"),
            ("4.", "LIFT0004", "A lost season pass can be blocked.", "R2"),
        ],
        read=(1, 2),
    )


def dog_licensing(w: Writer) -> None:
    w.heading("Dog licensing")
    w.table(
        ["ID", "Requirement", ""],
        [
            Section("Applications"),
            ("DL-1", "An owner applies once for each dog.", LEFT),
            ("DL-2", "The chip number is checked against the register.", LEFT),
            (UP, "A chip already registered is referred to an officer.", LEFT),
            Section("Renewal"),
            ("DL-3", "A licence is renewed every year.", LEFT),
            ("DL-4", "A second notice goes out after 30 days.", LEFT),
        ],
        read=(0, 1),
    )


def water_sports(w: Writer) -> None:
    w.heading("Water sports rental")
    w.table(
        ["ID", "Area", "Requirement", "Agreed by"],
        [
            ("WS1", "Booking", "A board is booked by the hour.", "Jo"),
            ("WS2", "", "A life jacket comes with every rental.", ""),
            ("WS3", "Safety", "", "Jo"),
            ("WS4", "Safety", "Rentals stop when the wind warning flag is up.", ""),
        ],
        read=(0, 2),
    )


def toll_road(w: Writer) -> None:
    w.heading("Toll road billing")
    w.table(
        ["Identifier", "Statement"],
        [
            ("TOLL-F-01", "A passage is billed to the plate's owner."),
            ("TOLL-F-02", "Electric vehicles pay the reduced rate."),
            ("TOLL-S-01", "Plate images are deleted once the bill is paid."),
            ("TOLL-S-02", "Staff see only the last bill unless they open a dispute."),
            ("TOLL-P-01", "A passage is billed within a day."),
        ],
        read=(0, 1),
    )


def escape_room(w: Writer) -> None:
    w.heading("Escape room bookings")
    for req_id, title, text in (
        ("UC-1", "Book a room", "A team books one room for a 60-minute slot."),
        ("UC-2", "Change team size", "The team size can be changed until the day before."),
        ("UC-3", "Gift voucher", "A voucher pays for one booking and gives no change."),
    ):
        w.card([(req_id, title), ("Statement", text), ("Verified by", "Demonstration")], req_id, text)
        w.para("")


def room_booking_french(w: Writer) -> None:
    w.heading("Réservation de salles")
    w.heading("Réservations", level=2)
    w.requirement_heading(
        "EXG-12",
        "EXG-12 Durée maximale",
        "Durée maximale",
        ["Une salle est réservée au plus quatre heures d'affilée."],
        level=3,
    )
    w.requirement_heading(
        "EXG-13",
        "EXG-13 Annulation",
        "Annulation",
        ["Une réservation peut être annulée jusqu'à la veille.", "La salle redevient alors disponible."],
        level=3,
    )
    w.heading("Accès", level=2)
    w.requirement_heading(
        "EXG-14", "EXG-14 Badge", "Badge", ["La porte s'ouvre avec le badge de la personne qui a réservé."], level=3
    )


def marathon_registration(w: Writer) -> None:
    w.heading("Marathon registration")
    w.heading("4 Registration")
    w.heading("4.1 Entry", level=2)
    w.numbered("4.1.1", "A runner must be 18 on race day.", mark=".")
    w.numbered("4.1.2", "A runner must give an emergency contact.", mark=".")
    w.heading("4.2 Numbers", level=2)
    w.numbered("4.2.1", "Race numbers must be posted two weeks before the race.", mark=".")
    w.numbered("4.2.2", "A number can be transferred once.", mark=".")


def locker_rental(w: Writer) -> None:
    w.heading("Locker rental")
    for req_id, text in (
        ("LK-1", "A locker is rented by the month."),
        ("LK-2", "The code changes with every new renter."),
        ("LK-3", "An overdue locker is not opened for 14 days."),
        ("LK-4", "Contents removed by staff are listed."),
    ):
        w.item(req_id, f"[{req_id}] {text}", text, style="List Number")


def observatory_tours(w: Writer) -> None:
    w.heading("Observatory tours")
    w.para("Tours run on clear evenings from October to March.")
    w.inline("OBS-4", "Each tour takes at most twelve visitors (OBS-4).")
    w.inline("OBS-5", "As set out in OBS-5, a cancelled tour is refunded in full.")
    w.inline("OBS-6", "The guide confirms the weather by 4 pm [OBS-6].")


def planetarium(w: Writer) -> None:
    w.heading("Planetarium shows")
    w.table(
        ["Req ID", "Requirement"],
        [
            ("PL-20", "A school can book the whole dome."),
            ("PL-21", "Latecomers are not admitted once the lights are down."),
            ("PL-22", "Each show lists its suitable age."),
        ],
        read=(0, 1),
    )
    w.heading("Accessibility", level=2)
    for req_id, text in (
        ("PL-30", "Six places are kept for wheelchair users."),
        ("PL-31", "An induction loop covers every seat."),
    ):
        w.card([("Req ID", req_id), ("Requirement", text), ("Source", "Access review")], req_id, text)
        w.para("")
    w.heading("Test coverage", level=2)
    w.table(["Req ID", "Tests"], [("PL-20", "TC-201"), ("PL-21", "TC-202")])


def loyalty_cards(w: Writer) -> None:
    w.heading("Till error codes")
    w.table(
        ["Code", "Meaning"],
        [
            ("ERR-001", "Card could not be read"),
            ("ERR-002", "Card has expired"),
            ("ERR-003", "Points service did not answer"),
        ],
    )
    w.heading("Card stock")
    w.table(["Item", "In store"], [("LC-500", "240"), ("LC-501", "80")])
    w.heading("Revision history")
    w.table(["Rev", "Who", "What"], [("A", "P. Novak", "First issue"), ("B", "P. Novak", "Added ERR-003")])


SPECS = [
    Spec("Tool library loans.docx", "id-first", tool_library),
    Spec("Community radio scheduling.docx", "id-later", community_radio),
    Spec("Farm shop till.docx", "no-header", farm_shop),
    Spec("Ski lift passes.docx", "number-column", ski_lift_passes),
    Spec("Dog licensing.docx", "merged-cells", dog_licensing),
    Spec("Water sports rental.docx", "empty-cells", water_sports),
    Spec("Toll road billing.docx", "several-prefixes", toll_road),
    Spec("Escape room bookings.docx", "table-per-requirement", escape_room),
    Spec("Réservation de salles.docx", "headings", room_booking_french, language="fr"),
    Spec("Marathon registration.docx", "numbered-paragraphs", marathon_registration),
    Spec("Locker rental.docx", "lists", locker_rental),
    Spec("Observatory tours.docx", "inline-ids", observatory_tours),
    Spec("Planetarium shows.docx", "two-layouts", planetarium),
    Spec("Till error codes.docx", "no-requirements", loyalty_cards),
]
