"""Idempotent database seeder for Online Books System catalogue, demo users, and reviews."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.catalogue.covers import build_book_cover_data_uri
from apps.catalogue.models import Author, Book, Genre, Review
from apps.orders.models import Coupon, Offer, PromoDiscountType, PromoTargetSegment

User = get_user_model()

SEEDED_MRP_BY_SLUG: dict[str, Decimal] = {
    "designing-data-intensive-applications": Decimal("1499.00"),
    "fluent-python": Decimal("1495.00"),
    "clean-code": Decimal("799.00"),
    "malgudi-days": Decimal("395.00"),
    "the-guide": Decimal("425.00"),
    "the-god-of-small-things": Decimal("499.00"),
    "database-system-concepts": Decimal("1195.00"),
    "atomic-habits": Decimal("699.00"),
    "deep-work": Decimal("599.00"),
    "indian-polity-for-civil-services": Decimal("950.00"),
}

GENRES_DATA = [
    {
        "name": "Programming",
        "slug": "programming",
        "description": (
            "Software architecture, systems design, Python craftsmanship, algorithms, "
            "and practical engineering references for modern builders."
        ),
    },
    {
        "name": "Fiction",
        "slug": "fiction",
        "description": (
            "Literary novels, contemporary Indian storytelling, historical sagas, and "
            "character-driven works chosen for enduring rereads."
        ),
    },
    {
        "name": "Education",
        "slug": "education",
        "description": (
            "Foundational undergraduate textbooks, computer science curricula, and "
            "structured study guides built for deep academic clarity."
        ),
    },
    {
        "name": "Self-Help",
        "slug": "self-help",
        "description": (
            "Evidence-backed books on focus, sustainable habits, deliberate reading, "
            "and thoughtful personal growth without hype."
        ),
    },
    {
        "name": "Competitive Examinations",
        "slug": "competitive-examinations",
        "description": (
            "Trusted Indian polity, quantitative aptitude, reasoning, and technical "
            "entrance companions for UPSC, GATE, SSC, and banking aspirants."
        ),
    },
]

AUTHORS_DATA = [
    {
        "name": "Martin Kleppmann",
        "bio": (
            "Distributed systems researcher and author known for bridging academic "
            "theory with real-world database and data-pipeline engineering."
        ),
    },
    {
        "name": "Robert C. Martin",
        "bio": (
            "Software engineer and educator specializing in clean object-oriented "
            "design, maintainable architecture, and developer craftsmanship."
        ),
    },
    {
        "name": "Luciano Ramalho",
        "bio": (
            "Principal Python consultant and educator focused on idiomatic Python, "
            "data models, concurrency, and expressive library design."
        ),
    },
    {
        "name": "R. K. Narayan",
        "bio": (
            "Pioneering Indian novelist celebrated for the fictional town of Malgudi, "
            "humane wit, and deceptively simple prose."
        ),
    },
    {
        "name": "Arundhati Roy",
        "bio": (
            "Booker Prize-winning Indian novelist and essayist recognized for lyrical "
            "language, intricate memory, and social observation."
        ),
    },
    {
        "name": "Jhumpa Lahiri",
        "bio": (
            "Pulitzer Prize-winning fiction writer exploring identity, diaspora, "
            "belonging, and quiet emotional turning points."
        ),
    },
    {
        "name": "Amitav Ghosh",
        "bio": (
            "Historian-novelist whose sweeping narratives trace maritime trade, "
            "migration, ecology, and South Asian history."
        ),
    },
    {
        "name": "E. Balagurusamy",
        "bio": (
            "Renowned Indian computer science educator and former vice-chancellor "
            "whose textbooks have guided generations of engineering students."
        ),
    },
    {
        "name": "Reema Thareja",
        "bio": (
            "Computer science professor and author of structured university manuals "
            "covering Python, C, and data structures."
        ),
    },
    {
        "name": "Abraham Silberschatz",
        "bio": (
            "Computer science professor at Yale University and co-author of classic "
            "textbooks on operating systems and database concepts."
        ),
    },
    {
        "name": "Cal Newport",
        "bio": (
            "Computer science professor and essayist writing on deep work, attention "
            "stewardship, and calm intellectual productivity."
        ),
    },
    {
        "name": "James Clear",
        "bio": (
            "Writer and researcher focused on behavioral psychology, compounding "
            "habits, and practical systems for daily improvement."
        ),
    },
    {
        "name": "M. Laxmikanth",
        "bio": (
            "Political science educator whose reference works on Indian Polity and "
            "governance are standard companions for civil services aspirants."
        ),
    },
    {
        "name": "R. S. Aggarwal",
        "bio": (
            "Veteran mathematics author celebrated across India for clear quantitative "
            "aptitude and logical reasoning manuals."
        ),
    },
]

BOOKS_DATA = [
    # Programming (5)
    {
        "title": "Designing Data-Intensive Applications",
        "slug": "designing-data-intensive-applications",
        "author": "Martin Kleppmann",
        "genre": "programming",
        "publisher_name": "O'Reilly Media",
        "isbn": "9781449373320",
        "price": Decimal("1249.00"),
        "stock": 3,
        "publication_date": date(2017, 3, 16),
        "page_count": 616,
        "description": (
            "An authoritative exploration of the principles behind reliable, scalable, "
            "and maintainable distributed data systems, replication, and consensus."
        ),
    },
    {
        "title": "Clean Architecture",
        "slug": "clean-architecture",
        "author": "Robert C. Martin",
        "genre": "programming",
        "publisher_name": "Pearson Education",
        "isbn": "9780134494166",
        "price": Decimal("649.00"),
        "stock": 18,
        "publication_date": date(2017, 9, 20),
        "page_count": 432,
        "description": (
            "Practical rules of software structure and component boundaries that keep "
            "large applications adaptable across frameworks and databases."
        ),
    },
    {
        "title": "Fluent Python",
        "slug": "fluent-python",
        "author": "Luciano Ramalho",
        "genre": "programming",
        "publisher_name": "O'Reilly Media",
        "isbn": "9781492056355",
        "price": Decimal("1195.00"),
        "stock": 14,
        "publication_date": date(2022, 4, 26),
        "page_count": 1012,
        "description": (
            "A deep dive into Python's data model, protocols, iterators, type hints, "
            "and idiomatic concurrency for intermediate and senior developers."
        ),
    },
    {
        "title": "Clean Code",
        "slug": "clean-code",
        "author": "Robert C. Martin",
        "genre": "programming",
        "publisher_name": "Pearson India",
        "isbn": "9780132350884",
        "price": Decimal("599.00"),
        "stock": 26,
        "publication_date": date(2008, 8, 1),
        "page_count": 464,
        "description": (
            "A handbook of agile software craftsmanship covering naming, small "
            "functions, unit testing discipline, and systematic refactoring."
        ),
    },
    {
        "title": "Python Programming with Problem Solving",
        "slug": "python-programming-with-problem-solving",
        "author": "Reema Thareja",
        "genre": "programming",
        "publisher_name": "Oxford University Press",
        "isbn": "9780199480173",
        "price": Decimal("475.00"),
        "stock": 22,
        "publication_date": date(2019, 6, 15),
        "page_count": 560,
        "description": (
            "Clear, classroom-tested introduction to Python syntax, algorithmic "
            "thinking, file handling, and object-oriented programming."
        ),
    },
    # Fiction (5)
    {
        "title": "Malgudi Days",
        "slug": "malgudi-days",
        "author": "R. K. Narayan",
        "genre": "fiction",
        "publisher_name": "Indian Thought Publications",
        "isbn": "9788185986173",
        "price": Decimal("295.00"),
        "stock": 34,
        "publication_date": date(2006, 1, 10),
        "page_count": 264,
        "description": (
            "Thirty-two timeless short stories set in the quiet South Indian town of "
            "Malgudi, illuminating everyday ambition, humor, and tenderness."
        ),
    },
    {
        "title": "The Guide",
        "slug": "the-guide",
        "author": "R. K. Narayan",
        "genre": "fiction",
        "publisher_name": "Indian Thought Publications",
        "isbn": "9788185986074",
        "price": Decimal("325.00"),
        "stock": 16,
        "publication_date": date(2007, 5, 1),
        "page_count": 240,
        "description": (
            "Sahitya Akademi Award-winning novel following Raju, a charismatic tour "
            "guide whose winding path leads to unexpected spiritual transformation."
        ),
    },
    {
        "title": "The God of Small Things",
        "slug": "the-god-of-small-things",
        "author": "Arundhati Roy",
        "genre": "fiction",
        "publisher_name": "Penguin Random House India",
        "isbn": "9780143028574",
        "price": Decimal("399.00"),
        "stock": 0,
        "publication_date": date(2002, 4, 15),
        "page_count": 356,
        "description": (
            "An unforgettable family story set in Kerala in 1969, examining childhood "
            "memory, caste boundaries, and the enduring weight of small moments."
        ),
    },
    {
        "title": "The Namesake",
        "slug": "the-namesake",
        "author": "Jhumpa Lahiri",
        "genre": "fiction",
        "publisher_name": "HarperCollins India",
        "isbn": "9788172238230",
        "price": Decimal("350.00"),
        "stock": 19,
        "publication_date": date(2004, 2, 1),
        "page_count": 304,
        "description": (
            "Following the Ganguli family from Calcutta to Massachusetts, a nuanced "
            "portrait of heritage, naming, and generational distance."
        ),
    },
    {
        "title": "Sea of Poppies",
        "slug": "sea-of-poppies",
        "author": "Amitav Ghosh",
        "genre": "fiction",
        "publisher_name": "Penguin India",
        "isbn": "9780143066699",
        "price": Decimal("499.00"),
        "stock": 4,
        "publication_date": date(2009, 5, 25),
        "page_count": 528,
        "description": (
            "The opening volume of the Ibis trilogy, weaving together sailors, "
            "zamindars, and migrants aboard a nineteenth-century schooner."
        ),
    },
    # Education (5)
    {
        "title": "Programming in ANSI C",
        "slug": "programming-in-ansi-c",
        "author": "E. Balagurusamy",
        "genre": "education",
        "publisher_name": "McGraw Hill Education",
        "isbn": "9789353165130",
        "price": Decimal("520.00"),
        "stock": 40,
        "publication_date": date(2019, 3, 1),
        "page_count": 544,
        "description": (
            "Structured university textbook teaching C fundamentals, pointers, "
            "memory management, and worked lab exercises for BCA and B.Tech courses."
        ),
    },
    {
        "title": "Object-Oriented Programming with C++",
        "slug": "object-oriented-programming-with-cpp",
        "author": "E. Balagurusamy",
        "genre": "education",
        "publisher_name": "McGraw Hill Education",
        "isbn": "9789389949186",
        "price": Decimal("545.00"),
        "stock": 28,
        "publication_date": date(2020, 7, 10),
        "page_count": 620,
        "description": (
            "Comprehensive syllabus-aligned treatment of classes, inheritance, "
            "templates, and Standard Template Library patterns."
        ),
    },
    {
        "title": "Data Structures Using C",
        "slug": "data-structures-using-c",
        "author": "Reema Thareja",
        "genre": "education",
        "publisher_name": "Oxford University Press",
        "isbn": "9780198099307",
        "price": Decimal("585.00"),
        "stock": 21,
        "publication_date": date(2014, 5, 1),
        "page_count": 572,
        "description": (
            "Step-by-step coverage of arrays, linked lists, stacks, queues, trees, "
            "and graph algorithms with full C implementations."
        ),
    },
    {
        "title": "Database System Concepts",
        "slug": "database-system-concepts",
        "author": "Abraham Silberschatz",
        "genre": "education",
        "publisher_name": "McGraw Hill Education",
        "isbn": "9780078022159",
        "price": Decimal("980.00"),
        "stock": 11,
        "publication_date": date(2019, 2, 14),
        "page_count": 1376,
        "description": (
            "Classic academic reference on relational algebra, SQL, ER modeling, "
            "normalization, indexing, and ACID transaction processing."
        ),
    },
    {
        "title": "Operating System Concepts",
        "slug": "operating-system-concepts",
        "author": "Abraham Silberschatz",
        "genre": "education",
        "publisher_name": "Wiley India",
        "isbn": "9788126554270",
        "price": Decimal("890.00"),
        "stock": 2,
        "publication_date": date(2018, 4, 20),
        "page_count": 944,
        "description": (
            "Foundational course text explaining process scheduling, deadlocks, "
            "virtual memory, file systems, and kernel synchronization."
        ),
    },
    # Self-Help (4)
    {
        "title": "Atomic Habits",
        "slug": "atomic-habits",
        "author": "James Clear",
        "genre": "self-help",
        "publisher_name": "Random House Business",
        "isbn": "9781847941831",
        "price": Decimal("499.00"),
        "stock": 35,
        "publication_date": date(2018, 10, 18),
        "page_count": 320,
        "description": (
            "A practical framework for building good habits and breaking bad ones "
            "through tiny daily systems rather than fleeting willpower."
        ),
    },
    {
        "title": "Deep Work",
        "slug": "deep-work",
        "author": "Cal Newport",
        "genre": "self-help",
        "publisher_name": "Piatkus",
        "isbn": "9780349411903",
        "price": Decimal("449.00"),
        "stock": 24,
        "publication_date": date(2016, 1, 5),
        "page_count": 304,
        "description": (
            "Rules for focused success in a distracted world, offering concrete "
            "scheduling rituals for demanding cognitive and creative work."
        ),
    },
    {
        "title": "Slow Productivity",
        "slug": "slow-productivity",
        "author": "Cal Newport",
        "genre": "self-help",
        "publisher_name": "Penguin Business",
        "isbn": "9780593544853",
        "price": Decimal("550.00"),
        "stock": 12,
        "publication_date": date(2024, 3, 5),
        "page_count": 256,
        "description": (
            "A calm philosophy of doing fewer things at a natural pace while "
            "obsessing over genuine craftsmanship and long-term impact."
        ),
    },
    {
        "title": "Digital Minimalism",
        "slug": "digital-minimalism",
        "author": "Cal Newport",
        "genre": "self-help",
        "publisher_name": "Penguin Life",
        "isbn": "9780241453575",
        "price": Decimal("395.00"),
        "stock": 0,
        "publication_date": date(2020, 1, 30),
        "page_count": 302,
        "description": (
            "Choosing a focused life in a noisy digital world by reclaiming "
            "solitude, analog hobbies, and intentional technology habits."
        ),
    },
    # Competitive Examinations (5)
    {
        "title": "Indian Polity for Civil Services",
        "slug": "indian-polity-for-civil-services",
        "author": "M. Laxmikanth",
        "genre": "competitive-examinations",
        "publisher_name": "McGraw Hill India",
        "isbn": "9789355325341",
        "price": Decimal("765.00"),
        "stock": 32,
        "publication_date": date(2023, 8, 12),
        "page_count": 980,
        "description": (
            "Authoritative chapter-by-chapter guide to constitutional frameworks, "
            "parliamentary procedure, federalism, and statutory bodies for UPSC."
        ),
    },
    {
        "title": "Objective Indian Polity",
        "slug": "objective-indian-polity",
        "author": "M. Laxmikanth",
        "genre": "competitive-examinations",
        "publisher_name": "McGraw Hill India",
        "isbn": "9789353166793",
        "price": Decimal("430.00"),
        "stock": 15,
        "publication_date": date(2021, 11, 2),
        "page_count": 480,
        "description": (
            "Topic-wise practice question bank with detailed answer keys designed "
            "to reinforce constitutional articles and Prelims accuracy."
        ),
    },
    {
        "title": "Quantitative Aptitude for Competitive Examinations",
        "slug": "quantitative-aptitude-for-competitive-examinations",
        "author": "R. S. Aggarwal",
        "genre": "competitive-examinations",
        "publisher_name": "S. Chand Publishing",
        "isbn": "9789352534029",
        "price": Decimal("625.00"),
        "stock": 45,
        "publication_date": date(2022, 1, 15),
        "page_count": 912,
        "description": (
            "Comprehensive problem sets covering arithmetic, algebra, data "
            "interpretation, and time-saving techniques for SSC, banking, and CAT."
        ),
    },
    {
        "title": "A Modern Approach to Verbal & Non-Verbal Reasoning",
        "slug": "modern-approach-verbal-non-verbal-reasoning",
        "author": "R. S. Aggarwal",
        "genre": "competitive-examinations",
        "publisher_name": "S. Chand Publishing",
        "isbn": "9789352832163",
        "price": Decimal("680.00"),
        "stock": 17,
        "publication_date": date(2021, 9, 10),
        "page_count": 880,
        "description": (
            "Extensive reasoning workbook covering syllogisms, seating puzzles, "
            "coding-decoding, and visual series with solved examples."
        ),
    },
    {
        "title": "Governance in India",
        "slug": "governance-in-india",
        "author": "M. Laxmikanth",
        "genre": "competitive-examinations",
        "publisher_name": "McGraw Hill India",
        "isbn": "9789354600371",
        "price": Decimal("510.00"),
        "stock": 9,
        "publication_date": date(2022, 6, 18),
        "page_count": 512,
        "description": (
            "Structured GS Paper-II companion exploring public administration, "
            "e-governance initiatives, citizen charters, and welfare delivery."
        ),
    },
]

REVIEWS_DATA = [
    {
        "user_email": "reader@booksystem.local",
        "book_slug": "designing-data-intensive-applications",
        "rating": 5,
        "comment": (
            "Every chapter clarifies distributed trade-offs that usually take years "
            "of production incidents to learn. Essential engineering reading."
        ),
    },
    {
        "user_email": "admin@booksystem.local",
        "book_slug": "designing-data-intensive-applications",
        "rating": 4,
        "comment": (
            "Dense and rewarding. Keep a notebook nearby when studying the consensus "
            "and stream-processing chapters."
        ),
    },
    {
        "user_email": "reader@booksystem.local",
        "book_slug": "fluent-python",
        "rating": 5,
        "comment": (
            "Transformed how I write Django services and custom data structures. The "
            "special-methods chapters alone justify keeping it on my desk."
        ),
    },
    {
        "user_email": "reader@booksystem.local",
        "book_slug": "malgudi-days",
        "rating": 5,
        "comment": (
            "Warm, unhurried storytelling. Each short story feels like visiting a "
            "familiar lane after monsoon rain."
        ),
    },
    {
        "user_email": "reader@booksystem.local",
        "book_slug": "database-system-concepts",
        "rating": 5,
        "comment": (
            "Crystal-clear explanations of normalization, B+ trees, and ACID "
            "guarantees. Helped tremendously during semester database projects."
        ),
    },
    {
        "user_email": "reader@booksystem.local",
        "book_slug": "deep-work",
        "rating": 4,
        "comment": (
            "Practical scheduling rituals that helped me carve out two uninterrupted "
            "hours each morning for reading and coding."
        ),
    },
    {
        "user_email": "reader@booksystem.local",
        "book_slug": "indian-polity-for-civil-services",
        "rating": 5,
        "comment": (
            "Well-organized tables and crisp constitutional references make revision "
            "far less overwhelming."
        ),
    },
    {
        "user_email": "admin@booksystem.local",
        "book_slug": "atomic-habits",
        "rating": 5,
        "comment": (
            "Actionable and concise. The habit-stacking framework pairs cleanly with "
            "our annual reading goal tracker."
        ),
    },
]


class Command(BaseCommand):
    """Seed realistic genres, authors, books, demo users, and sample reviews idempotently."""

    help = "Populate the database with 5 genres, 14 authors, 24 books, demo users, and reviews."

    @transaction.atomic
    def handle(self, *args, **options) -> None:
        if not settings.ALLOW_DEMO_DATA:
            raise CommandError("Demo fixtures require DJANGO_ENV=demo and DJANGO_DEBUG=True.")
        genres_by_slug: dict[str, Genre] = {}
        for g in GENRES_DATA:
            genre, _ = Genre.objects.update_or_create(
                slug=g["slug"],
                defaults={"name": g["name"], "description": g["description"]},
            )
            genres_by_slug[genre.slug] = genre

        authors_by_name: dict[str, Author] = {}
        for a in AUTHORS_DATA:
            author, _ = Author.objects.update_or_create(
                name=a["name"],
                defaults={"bio": a["bio"]},
            )
            authors_by_name[author.name] = author

        books_by_slug: dict[str, Book] = {}
        for b in BOOKS_DATA:
            genre = genres_by_slug[b["genre"]]
            author = authors_by_name[b["author"]]
            cover_uri = build_book_cover_data_uri(
                title=b["title"],
                author_name=author.name,
                genre_slug=genre.slug,
                genre_name=genre.name,
                isbn=b["isbn"],
            )
            book, _ = Book.objects.update_or_create(
                isbn=b["isbn"],
                defaults={
                    "title": b["title"],
                    "slug": b["slug"],
                    "author": author,
                    "genre": genre,
                    "publisher_name": b["publisher_name"],
                    "price": b["price"],
                    "mrp": SEEDED_MRP_BY_SLUG.get(b["slug"]),
                    "stock": b["stock"],
                    "cover_url": cover_uri,
                    "publication_date": b["publication_date"],
                    "language": "English",
                    "page_count": b["page_count"],
                    "description": b["description"],
                },
            )
            books_by_slug[book.slug] = book

        admin_user, _ = User.objects.update_or_create(
            email="admin@booksystem.local",
            defaults={
                "username": "admin",
                "first_name": "Archival",
                "last_name": "Admin",
                "role": User.Role.ADMIN,
                "is_staff": True,
                "is_superuser": True,
                "is_active": True,
            },
        )
        admin_user.set_password("Admin@12345")
        admin_user.save(update_fields=["password"])

        reader_user, _ = User.objects.update_or_create(
            email="reader@booksystem.local",
            defaults={
                "username": "reader",
                "first_name": "Aarav",
                "last_name": "Kulkarni",
                "role": User.Role.CUSTOMER,
                "is_staff": False,
                "is_superuser": False,
                "is_active": True,
                "annual_reading_goal": 18,
            },
        )
        reader_user.set_password("Reader@12345")
        reader_user.save(update_fields=["password"])
        reader_user.favorite_genres.set(
            [genres_by_slug["programming"], genres_by_slug["fiction"]]
        )

        users_by_email = {
            admin_user.email: admin_user,
            reader_user.email: reader_user,
        }

        for r in REVIEWS_DATA:
            Review.objects.update_or_create(
                user=users_by_email[r["user_email"]],
                book=books_by_slug[r["book_slug"]],
                defaults={
                    "rating": r["rating"],
                    "comment": r["comment"],
                },
            )

        now = timezone.now()
        promo_start = now - timedelta(days=1)
        promo_end = now + timedelta(days=60)

        Offer.objects.update_or_create(
            title="Fiction Shelf Reading Week",
            defaults={
                "badge_text": "10% OFF",
                "scope": Offer.Scope.GENRE,
                "genre": genres_by_slug["fiction"],
                "book": None,
                "target_segment": PromoTargetSegment.ALL_USERS,
                "discount_type": PromoDiscountType.PERCENTAGE,
                "discount_value": Decimal("10.00"),
                "valid_from": promo_start,
                "valid_until": promo_end,
                "is_active": True,
            },
        )

        Coupon.objects.update_or_create(
            code="WELCOME15",
            defaults={
                "description": "15% off on orders above ₹499 (up to ₹200)",
                "visibility": Coupon.Visibility.PUBLIC,
                "target_segment": PromoTargetSegment.ALL_USERS,
                "discount_type": PromoDiscountType.PERCENTAGE,
                "discount_value": Decimal("15.00"),
                "min_order_amount": Decimal("499.00"),
                "max_discount_amount": Decimal("200.00"),
                "per_user_limit": 2,
                "valid_from": promo_start,
                "valid_until": promo_end,
                "is_active": True,
            },
        )
        Coupon.objects.update_or_create(
            code="SECRET50",
            defaults={
                "description": "Unlisted ₹50 reward on orders above ₹299",
                "visibility": Coupon.Visibility.UNLISTED,
                "target_segment": PromoTargetSegment.ALL_USERS,
                "discount_type": PromoDiscountType.FIXED,
                "discount_value": Decimal("50.00"),
                "min_order_amount": Decimal("299.00"),
                "max_discount_amount": None,
                "per_user_limit": 1,
                "valid_from": promo_start,
                "valid_until": promo_end,
                "is_active": True,
            },
        )
        vip_coupon, _ = Coupon.objects.update_or_create(
            code="VIPREADER20",
            defaults={
                "description": "Exclusive 20% VIP reward for Aarav Kulkarni (up to ₹250)",
                "visibility": Coupon.Visibility.TARGETED,
                "target_segment": PromoTargetSegment.SPECIFIC_USERS,
                "discount_type": PromoDiscountType.PERCENTAGE,
                "discount_value": Decimal("20.00"),
                "min_order_amount": Decimal("499.00"),
                "max_discount_amount": Decimal("250.00"),
                "per_user_limit": 2,
                "valid_from": promo_start,
                "valid_until": promo_end,
                "is_active": True,
            },
        )
        vip_coupon.allowed_users.set([reader_user])

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {Genre.objects.count()} genres, "
                f"{Author.objects.count()} authors, "
                f"{Book.objects.count()} books, "
                f"{Review.objects.count()} reviews, "
                f"and {Coupon.objects.count()} coupons."
            )
        )
