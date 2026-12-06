"""Management command to fetch Open Library metadata and build demo_data/*.json fixtures."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand
from PIL import Image, UnidentifiedImageError

from apps.catalogue.covers import build_book_cover_data_uri
from apps.core.validators import (
    validate_address_line,
    validate_book_description,
    validate_book_title,
    validate_city,
    validate_indian_mobile,
    validate_indian_pincode,
    validate_isbn13,
    validate_non_negative_stock,
    validate_page_count,
    validate_person_name,
    validate_positive_price,
    validate_rating,
    validate_reading_goal,
    validate_review_comment,
    validate_state,
    validate_username,
)
from apps.orders.constants import FREE_DELIVERY_THRESHOLD, STANDARD_DELIVERY_FEE
from apps.orders.models import Coupon, Offer, Order, PromoDiscountType, PromoTargetSegment

USER_AGENT = "OnlineBooksSystem/1.0 (+https://github.com/online-books-system)"

GENRES_CATALOG: list[dict[str, str]] = [
    {
        "name": "Software Engineering",
        "slug": "software-engineering",
        "description": (
            "Foundational works on distributed systems, clean architecture, refactoring, "
            "and Python craftsmanship. Curated for practicing engineers, students, and technical leads."
        ),
    },
    {
        "name": "Indian Literature",
        "slug": "indian-literature",
        "description": (
            "Enduring novels and short-story collections tracing small-town life, family memory, "
            "migration, and postcolonial history across the Indian subcontinent."
        ),
    },
    {
        "name": "Competitive Examinations",
        "slug": "competitive-examinations",
        "description": (
            "Authoritative Polity, Indian Economy, Art & Culture, and quantitative aptitude manuals "
            "trusted by UPSC Civil Services, GATE, SSC, and banking aspirants."
        ),
    },
    {
        "name": "Self-Help & Productivity",
        "slug": "self-help-productivity",
        "description": (
            "Research-backed guides on compounding habits, deep focus, calm craftsmanship, "
            "and thoughtful personal finance without empty hustle slogans."
        ),
    },
    {
        "name": "History & Biography",
        "slug": "history-biography",
        "description": (
            "Magisterial histories of modern India, South Asian empires, and deeply researched "
            "biographies of scientists, artists, and builders."
        ),
    },
    {
        "name": "Science & Cosmos",
        "slug": "science-cosmos",
        "description": (
            "Illuminating explorations of astrophysics, genetics, medical history, and scientific "
            "skepticism written with clarity for curious general readers."
        ),
    },
    {
        "name": "Business & Economics",
        "slug": "business-economics",
        "description": (
            "Rigorous analysis of global finance, development economics, behavioral decision-making, "
            "and Indian macroeconomic policy."
        ),
    },
    {
        "name": "Philosophy & Stoicism",
        "slug": "philosophy-stoicism",
        "description": (
            "Classical Stoic texts and modern existential essays examining resilience, civic duty, "
            "inner stillness, and purpose under adversity."
        ),
    },
    {
        "name": "Mystery & Thrillers",
        "slug": "mystery-thrillers",
        "description": (
            "Classic golden-age whodunits, Victorian detective mysteries, and atmospheric Nordic "
            "investigative thrillers crafted with tight plotting."
        ),
    },
    {
        "name": "Design & Creativity",
        "slug": "design-creativity",
        "description": (
            "Essential studies on human-centered usability, everyday industrial design, web clarity, "
            "and sustainable creative practice."
        ),
    },
]

AUTHORS_CATALOG: list[dict[str, str]] = [
    {
        "name": "Martin Kleppmann",
        "bio": (
            "Distributed systems researcher at the University of Cambridge and software engineer "
            "known for bridging academic theory with real-world database and data-pipeline design."
        ),
    },
    {
        "name": "Robert C. Martin",
        "bio": (
            "Veteran software engineer and educator specializing in clean object-oriented design, "
            "solid component boundaries, and disciplined developer craftsmanship."
        ),
    },
    {
        "name": "Luciano Ramalho",
        "bio": (
            "Principal Python consultant and educator focused on Python's data model, protocols, "
            "iterators, and expressive library architecture."
        ),
    },
    {
        "name": "Martin Fowler",
        "bio": (
            "Chief Scientist at Thoughtworks and prolific author on refactoring, enterprise "
            "architecture patterns, and evolutionary software design."
        ),
    },
    {
        "name": "R. K. Narayan",
        "bio": (
            "Pioneering Indian novelist celebrated for the fictional town of Malgudi, humane wit, "
            "and luminous, unhurried English prose."
        ),
    },
    {
        "name": "Arundhati Roy",
        "bio": (
            "Booker Prize-winning Indian novelist and essayist recognized for lyrical storytelling, "
            "intricate family memory, and sharp social observation."
        ),
    },
    {
        "name": "Jhumpa Lahiri",
        "bio": (
            "Pulitzer Prize-winning fiction writer exploring cultural inheritance, diaspora, "
            "belonging, and quiet emotional turning points."
        ),
    },
    {
        "name": "Amitav Ghosh",
        "bio": (
            "Historian-novelist whose sweeping narratives trace maritime trade, migration, "
            "ecology, and interconnected South Asian histories."
        ),
    },
    {
        "name": "M. Laxmikanth",
        "bio": (
            "Political science educator whose structured works on Indian Polity and governance "
            "serve as standard reference companions for civil services aspirants."
        ),
    },
    {
        "name": "R. S. Aggarwal",
        "bio": (
            "Veteran Indian mathematics author trusted by generations of students for clear "
            "quantitative aptitude and logical reasoning workbooks."
        ),
    },
    {
        "name": "Nitin Singhania",
        "bio": (
            "Civil servant and author of widely adopted UPSC preparation manuals covering Indian "
            "heritage, art, culture, and economic policy."
        ),
    },
    {
        "name": "James Clear",
        "bio": (
            "Writer and researcher focused on behavioral psychology, compounding habits, and "
            "practical daily systems for sustained personal improvement."
        ),
    },
    {
        "name": "Cal Newport",
        "bio": (
            "Computer science professor at Georgetown University and essayist writing on deep work, "
            "digital minimalism, and unhurried intellectual craftsmanship."
        ),
    },
    {
        "name": "Morgan Housel",
        "bio": (
            "Financial essayist and partner at Collaborative Fund examining the timeless human "
            "behaviors behind saving, risk, greed, and long-term compounding."
        ),
    },
    {
        "name": "Ramachandra Guha",
        "bio": (
            "Indian historian and biographer widely admired for chronicle histories of independent "
            "India, environmental movements, and Mahatma Gandhi."
        ),
    },
    {
        "name": "William Dalrymple",
        "bio": (
            "Scottish historian and writer based in India whose deeply archival books illuminate "
            "Mughal Delhi, the East India Company, and South Asian cultural crossroads."
        ),
    },
    {
        "name": "Walter Isaacson",
        "bio": (
            "Biographer and historian known for vivid, extensively researched portraits of "
            "innovators at the intersection of science, art, and technology."
        ),
    },
    {
        "name": "Yuval Noah Harari",
        "bio": (
            "Historian and professor at the Hebrew University of Jerusalem exploring macro-historical "
            "transitions across human cognition, agriculture, and technology."
        ),
    },
    {
        "name": "Carl Sagan",
        "bio": (
            "Planetary scientist, astrophysicist, and Pulitzer Prize-winning author who inspired "
            "millions with poetic reflections on the cosmos and scientific inquiry."
        ),
    },
    {
        "name": "Stephen Hawking",
        "bio": (
            "Theoretical physicist and Lucasian Professor of Mathematics at Cambridge renowned for "
            "groundbreaking work on black holes, cosmology, and accessible science writing."
        ),
    },
    {
        "name": "Siddhartha Mukherjee",
        "bio": (
            "Physician-scientist and Pulitzer Prize-winning author weaving laboratory discovery "
            "with human stories across oncology, genetics, and cellular biology."
        ),
    },
    {
        "name": "Raghuram Rajan",
        "bio": (
            "Economist, University of Chicago professor, and former Governor of the Reserve Bank of "
            "India writing on financial crises, institutions, and inclusive growth."
        ),
    },
    {
        "name": "Daniel Kahneman",
        "bio": (
            "Nobel Prize-winning psychologist whose pioneering research with Amos Tversky reshaped "
            "modern behavioral economics and judgment under uncertainty."
        ),
    },
    {
        "name": "Abhijit V. Banerjee",
        "bio": (
            "Nobel Laureate economist at MIT whose empirical field research has transformed global "
            "development policy and poverty alleviation."
        ),
    },
    {
        "name": "Marcus Aurelius",
        "bio": (
            "Roman emperor and Stoic philosopher whose private notebooks offer enduring reflections "
            "on self-discipline, mortality, and principled leadership."
        ),
    },
    {
        "name": "Viktor E. Frankl",
        "bio": (
            "Viennese neurologist, psychiatrist, and Holocaust survivor who founded logotherapy "
            "around humanity's enduring search for meaning."
        ),
    },
    {
        "name": "Ryan Holiday",
        "bio": (
            "Author and modern Stoic interpreter translating ancient Greek and Roman ethical "
            "frameworks into actionable habits for resilience and clarity."
        ),
    },
    {
        "name": "Seneca",
        "bio": (
            "Roman Stoic philosopher, dramatist, and statesman whose epistles on time, grief, "
            "and equanimity remain remarkably modern two millennia later."
        ),
    },
    {
        "name": "Agatha Christie",
        "bio": (
            "The Queen of Mystery, creator of Hercule Poirot and Miss Marple, celebrated worldwide "
            "for ingenious puzzle plots and razor-sharp psychological twists."
        ),
    },
    {
        "name": "Arthur Conan Doyle",
        "bio": (
            "British physician and writer who introduced Sherlock Holmes and Dr. Watson, defining "
            "deductive detective fiction for generations of readers."
        ),
    },
    {
        "name": "Stieg Larsson",
        "bio": (
            "Swedish investigative journalist and novelist behind the Millennium trilogy, blending "
            "forensic reporting with taut modern suspense."
        ),
    },
    {
        "name": "Don Norman",
        "bio": (
            "Cognitive scientist and usability pioneer who coined user experience design and "
            "championed intuitive, human-centered everyday products."
        ),
    },
    {
        "name": "Austin Kleon",
        "bio": (
            "Writer and visual artist celebrated for concise, illustrated manifestos on creative "
            "influence, sharing unfinished work, and staying resilient."
        ),
    },
    {
        "name": "Steve Krug",
        "bio": (
            "Web usability consultant whose plainspoken principles on intuitive navigation and "
            "lightweight testing transformed digital product design."
        ),
    },
]

# 70 curated real-world books across all 10 genres (7 per genre) and 34 authors.
BOOKS_CATALOG: list[dict[str, Any]] = [
    # --- Software Engineering (7) ---
    {
        "title": "Designing Data-Intensive Applications",
        "slug": "designing-data-intensive-applications",
        "author": "Martin Kleppmann",
        "genre": "software-engineering",
        "publisher_name": "O'Reilly Media",
        "isbn": "9781449373320",
        "mrp": "1499.00",
        "price": "1249.00",
        "stock": 3,
        "publication_date": "2017-03-16",
        "page_count": 616,
        "fallback_description": (
            "An authoritative exploration of the principles behind reliable, scalable, and "
            "maintainable distributed data systems. Covers replication, partitioning, consensus, "
            "batch pipelines, and stream processing with crystal-clear engineering trade-offs."
        ),
    },
    {
        "title": "Clean Code",
        "slug": "clean-code",
        "author": "Robert C. Martin",
        "genre": "software-engineering",
        "publisher_name": "Pearson India",
        "isbn": "9780132350884",
        "mrp": "799.00",
        "price": "599.00",
        "stock": 26,
        "publication_date": "2008-08-01",
        "page_count": 464,
        "fallback_description": (
            "A practical handbook of agile software craftsmanship examining meaningful naming, "
            "focused functions, unit testing discipline, and systematic refactoring. Packed with "
            "real case studies showing how messy modules evolve into readable codebases."
        ),
    },
    {
        "title": "Clean Architecture",
        "slug": "clean-architecture",
        "author": "Robert C. Martin",
        "genre": "software-engineering",
        "publisher_name": "Pearson Education",
        "isbn": "9780134494166",
        "mrp": "849.00",
        "price": "649.00",
        "stock": 18,
        "publication_date": "2017-09-20",
        "page_count": 432,
        "fallback_description": (
            "Direct rules of software structure and component boundaries that keep large systems "
            "adaptable across web frameworks, databases, and delivery mechanisms. Explains SOLID "
            "principles at the architectural scale for long-lived applications."
        ),
    },
    {
        "title": "The Clean Coder",
        "slug": "the-clean-coder",
        "author": "Robert C. Martin",
        "genre": "software-engineering",
        "publisher_name": "Pearson Education",
        "isbn": "9780137081073",
        "mrp": "750.00",
        "price": "575.00",
        "stock": 14,
        "publication_date": "2011-05-13",
        "page_count": 256,
        "fallback_description": (
            "A candid guide to professional conduct, estimation, test-driven discipline, and "
            "handling pressure in software teams. Helps developers communicate clearly with "
            "stakeholders while protecting engineering quality."
        ),
    },
    {
        "title": "Fluent Python",
        "slug": "fluent-python",
        "author": "Luciano Ramalho",
        "genre": "software-engineering",
        "publisher_name": "O'Reilly Media",
        "isbn": "9781492056355",
        "mrp": "1495.00",
        "price": "1195.00",
        "stock": 15,
        "publication_date": "2022-04-26",
        "page_count": 1012,
        "fallback_description": (
            "A deep dive into Python's data model, protocols, iterators, type hints, and modern "
            "concurrency patterns. Written for intermediate and senior Python engineers aiming to "
            "write concise, idiomatic, high-leverage libraries."
        ),
    },
    {
        "title": "Refactoring",
        "slug": "refactoring-fowler",
        "author": "Martin Fowler",
        "genre": "software-engineering",
        "publisher_name": "Addison-Wesley",
        "isbn": "9780134757599",
        "mrp": "1199.00",
        "price": "949.00",
        "stock": 11,
        "publication_date": "2018-11-19",
        "page_count": 448,
        "fallback_description": (
            "The definitive catalog of behavior-preserving transformations for improving existing "
            "code structure safely. Demonstrates how small, test-backed edits eliminate technical "
            "debt without halting feature delivery."
        ),
    },
    {
        "title": "Patterns of Enterprise Application Architecture",
        "slug": "patterns-of-enterprise-application-architecture",
        "author": "Martin Fowler",
        "genre": "software-engineering",
        "publisher_name": "Addison-Wesley",
        "isbn": "9780321127426",
        "mrp": "1299.00",
        "price": "1049.00",
        "stock": 9,
        "publication_date": "2002-11-15",
        "page_count": 560,
        "fallback_description": (
            "A timeless reference cataloging over forty battle-tested patterns for domain logic, "
            "object-relational mapping, concurrency control, and service layering in enterprise "
            "software platforms."
        ),
    },
    # --- Indian Literature (7) ---
    {
        "title": "Malgudi Days",
        "slug": "malgudi-days",
        "author": "R. K. Narayan",
        "genre": "indian-literature",
        "publisher_name": "Indian Thought Publications",
        "isbn": "9788185986173",
        "mrp": "395.00",
        "price": "295.00",
        "stock": 34,
        "publication_date": "2006-01-10",
        "page_count": 264,
        "fallback_description": (
            "Thirty-two beloved short stories set in the quiet South Indian town of Malgudi, "
            "illuminating everyday ambition, gentle irony, and human warmth. Each vignette captures "
            "ordinary citizens navigating life's unexpected turns."
        ),
    },
    {
        "title": "The Guide",
        "slug": "the-guide",
        "author": "R. K. Narayan",
        "genre": "indian-literature",
        "publisher_name": "Indian Thought Publications",
        "isbn": "9788185986074",
        "mrp": "425.00",
        "price": "325.00",
        "stock": 19,
        "publication_date": "2007-05-01",
        "page_count": 240,
        "fallback_description": (
            "Sahitya Akademi Award-winning novel following Raju, a resourceful railway tour guide "
            "whose tangled choices lead him from prison to reluctant spiritual leadership in a "
            "drought-stricken village."
        ),
    },
    {
        "title": "Swami and Friends",
        "slug": "swami-and-friends",
        "author": "R. K. Narayan",
        "genre": "indian-literature",
        "publisher_name": "Indian Thought Publications",
        "isbn": "9788185986005",
        "mrp": "325.00",
        "price": "249.00",
        "stock": 22,
        "publication_date": "2006-03-01",
        "page_count": 208,
        "fallback_description": (
            "R. K. Narayan's radiant debut introducing ten-year-old Swaminathan and his spirited "
            "friends in colonial-era Malgudi. Brims with cricket matches, schoolyard mischief, "
            "and tender nostalgia."
        ),
    },
    {
        "title": "The God of Small Things",
        "slug": "the-god-of-small-things",
        "author": "Arundhati Roy",
        "genre": "indian-literature",
        "publisher_name": "Penguin Random House India",
        "isbn": "9780143028574",
        "mrp": "499.00",
        "price": "399.00",
        "stock": 0,
        "publication_date": "2002-04-15",
        "page_count": 356,
        "fallback_description": (
            "An unforgettable Booker Prize-winning story set in Kerala in 1969, tracing fraternal "
            "twins Estha and Rahel across childhood wonder, caste boundaries, and the lasting "
            "aftershocks of a single fateful week."
        ),
    },
    {
        "title": "The Ministry of Utmost Happiness",
        "slug": "the-ministry-of-utmost-happiness",
        "author": "Arundhati Roy",
        "genre": "indian-literature",
        "publisher_name": "Hamish Hamilton",
        "isbn": "9780670089635",
        "mrp": "699.00",
        "price": "499.00",
        "stock": 13,
        "publication_date": "2017-06-06",
        "page_count": 444,
        "fallback_description": (
            "A kaleidoscopic narrative spanning Old Delhi's Jannat Guest House and Kashmir's "
            "valleys, weaving unforgettable portraits of resilience, grief, and chosen family "
            "across contemporary India."
        ),
    },
    {
        "title": "The Namesake",
        "slug": "the-namesake",
        "author": "Jhumpa Lahiri",
        "genre": "indian-literature",
        "publisher_name": "HarperCollins India",
        "isbn": "9788172238230",
        "mrp": "450.00",
        "price": "350.00",
        "stock": 20,
        "publication_date": "2004-02-01",
        "page_count": 304,
        "fallback_description": (
            "Following the Ganguli family from Calcutta to Massachusetts, this finely observed "
            "novel examines heritage, the weight of a name, and the quiet negotiations between "
            "immigrant parents and their American-born son."
        ),
    },
    {
        "title": "Sea of Poppies",
        "slug": "sea-of-poppies",
        "author": "Amitav Ghosh",
        "genre": "indian-literature",
        "publisher_name": "Penguin India",
        "isbn": "9780143066699",
        "mrp": "599.00",
        "price": "479.00",
        "stock": 4,
        "publication_date": "2009-05-25",
        "page_count": 528,
        "fallback_description": (
            "The opening volume of the acclaimed Ibis trilogy, gathering sailors, dispossessed "
            "farmers, zamindars, and migrants aboard a nineteenth-century schooner bound across "
            "the Indian Ocean."
        ),
    },
    # --- Competitive Examinations (7) ---
    {
        "title": "Indian Polity for Civil Services",
        "slug": "indian-polity-for-civil-services",
        "author": "M. Laxmikanth",
        "genre": "competitive-examinations",
        "publisher_name": "McGraw Hill India",
        "isbn": "9789355325341",
        "mrp": "950.00",
        "price": "765.00",
        "stock": 32,
        "publication_date": "2023-08-12",
        "page_count": 980,
        "fallback_description": (
            "Authoritative chapter-by-chapter guide to constitutional frameworks, fundamental "
            "rights, parliamentary procedure, federalism, and statutory bodies. The indispensable "
            "cornerstone for UPSC Prelims and Mains preparation."
        ),
    },
    {
        "title": "Objective Indian Polity",
        "slug": "objective-indian-polity",
        "author": "M. Laxmikanth",
        "genre": "competitive-examinations",
        "publisher_name": "McGraw Hill India",
        "isbn": "9789353166793",
        "mrp": "550.00",
        "price": "430.00",
        "stock": 18,
        "publication_date": "2021-11-02",
        "page_count": 480,
        "fallback_description": (
            "Topic-wise multiple-choice question bank with explanatory answer keys built to "
            "reinforce constitutional articles, amendments, and state PSC accuracy under timed "
            "examination conditions."
        ),
    },
    {
        "title": "Governance in India",
        "slug": "governance-in-india",
        "author": "M. Laxmikanth",
        "genre": "competitive-examinations",
        "publisher_name": "McGraw Hill India",
        "isbn": "9789354600371",
        "mrp": "640.00",
        "price": "510.00",
        "stock": 11,
        "publication_date": "2022-06-18",
        "page_count": 512,
        "fallback_description": (
            "Structured General Studies Paper II companion exploring public administration, "
            "e-governance initiatives, citizen charters, regulatory institutions, and welfare "
            "delivery mechanisms across India."
        ),
    },
    {
        "title": "Quantitative Aptitude for Competitive Examinations",
        "slug": "quantitative-aptitude-for-competitive-examinations",
        "author": "R. S. Aggarwal",
        "genre": "competitive-examinations",
        "publisher_name": "S. Chand Publishing",
        "isbn": "9789352534029",
        "mrp": "795.00",
        "price": "625.00",
        "stock": 45,
        "publication_date": "2022-01-15",
        "page_count": 912,
        "fallback_description": (
            "Comprehensive problem sets covering arithmetic, algebra, geometry, and data "
            "interpretation with step-by-step shortcuts tailored for SSC, banking, railway, and "
            "management entrance tests."
        ),
    },
    {
        "title": "A Modern Approach to Verbal & Non-Verbal Reasoning",
        "slug": "modern-approach-verbal-non-verbal-reasoning",
        "author": "R. S. Aggarwal",
        "genre": "competitive-examinations",
        "publisher_name": "S. Chand Publishing",
        "isbn": "9789352832163",
        "mrp": "850.00",
        "price": "680.00",
        "stock": 17,
        "publication_date": "2021-09-10",
        "page_count": 880,
        "fallback_description": (
            "Extensive logical reasoning manual featuring syllogisms, seating arrangements, "
            "coding-decoding, and visual pattern series with thousands of solved and practice "
            "questions."
        ),
    },
    {
        "title": "Indian Art and Culture",
        "slug": "indian-art-and-culture",
        "author": "Nitin Singhania",
        "genre": "competitive-examinations",
        "publisher_name": "McGraw Hill India",
        "isbn": "9789354601804",
        "mrp": "825.00",
        "price": "650.00",
        "stock": 21,
        "publication_date": "2022-02-20",
        "page_count": 720,
        "fallback_description": (
            "Richly illustrated reference covering temple architecture, classical music and dance "
            "traditions, miniature paintings, literature, and philosophical schools tailored for "
            "UPSC Civil Services."
        ),
    },
    {
        "title": "Indian Economy for Civil Services",
        "slug": "indian-economy-for-civil-services",
        "author": "Nitin Singhania",
        "genre": "competitive-examinations",
        "publisher_name": "McGraw Hill India",
        "isbn": "9789354601163",
        "mrp": "760.00",
        "price": "595.00",
        "stock": 2,
        "publication_date": "2022-08-05",
        "page_count": 640,
        "fallback_description": (
            "Clear synthesis of macroeconomic indicators, fiscal policy, banking reforms, "
            "agriculture, and Union Budget trends structured specifically for Prelims and GS "
            "Paper III mastery."
        ),
    },
    # --- Self-Help & Productivity (7) ---
    {
        "title": "Atomic Habits",
        "slug": "atomic-habits",
        "author": "James Clear",
        "genre": "self-help-productivity",
        "publisher_name": "Random House Business",
        "isbn": "9781847941831",
        "mrp": "699.00",
        "price": "499.00",
        "stock": 35,
        "publication_date": "2018-10-18",
        "page_count": 320,
        "fallback_description": (
            "A proven framework for building durable habits and breaking counterproductive loops "
            "through tiny one-percent daily systems, environment design, and identity-based "
            "routines."
        ),
    },
    {
        "title": "Deep Work",
        "slug": "deep-work",
        "author": "Cal Newport",
        "genre": "self-help-productivity",
        "publisher_name": "Piatkus",
        "isbn": "9780349411903",
        "mrp": "599.00",
        "price": "449.00",
        "stock": 24,
        "publication_date": "2016-01-05",
        "page_count": 304,
        "fallback_description": (
            "Rules for focused success in a distracted world, offering concrete scheduling rituals, "
            "attention-training habits, and practical methods to master complex cognitive skills "
            "rapidly."
        ),
    },
    {
        "title": "Digital Minimalism",
        "slug": "digital-minimalism",
        "author": "Cal Newport",
        "genre": "self-help-productivity",
        "publisher_name": "Penguin Life",
        "isbn": "9780241453575",
        "mrp": "499.00",
        "price": "395.00",
        "stock": 0,
        "publication_date": "2020-01-30",
        "page_count": 302,
        "fallback_description": (
            "Choosing a focused life in a noisy digital era through a thirty-day digital "
            "declutter, intentional tool selection, high-quality analog leisure, and reclaimed "
            "solitude."
        ),
    },
    {
        "title": "Slow Productivity",
        "slug": "slow-productivity",
        "author": "Cal Newport",
        "genre": "self-help-productivity",
        "publisher_name": "Penguin Business",
        "isbn": "9780593544853",
        "mrp": "699.00",
        "price": "550.00",
        "stock": 14,
        "publication_date": "2024-03-05",
        "page_count": 256,
        "fallback_description": (
            "A sustainable philosophy of doing fewer things, working at a natural seasonal pace, "
            "and obsessing over genuine craftsmanship instead of performative busyness."
        ),
    },
    {
        "title": "So Good They Can't Ignore You",
        "slug": "so-good-they-cant-ignore-you",
        "author": "Cal Newport",
        "genre": "self-help-productivity",
        "publisher_name": "Grand Central Publishing",
        "isbn": "9781455509126",
        "mrp": "550.00",
        "price": "425.00",
        "stock": 16,
        "publication_date": "2012-09-18",
        "page_count": 288,
        "fallback_description": (
            "Challenges the cliché to follow your passion, arguing instead that rare and valuable "
            "skills built through deliberate practice unlock autonomy, craft pride, and fulfilling "
            "careers."
        ),
    },
    {
        "title": "The Psychology of Money",
        "slug": "the-psychology-of-money",
        "author": "Morgan Housel",
        "genre": "self-help-productivity",
        "publisher_name": "Jaico Publishing House",
        "isbn": "9780857197689",
        "mrp": "499.00",
        "price": "349.00",
        "stock": 38,
        "publication_date": "2020-09-08",
        "page_count": 256,
        "fallback_description": (
            "Nineteen concise stories revealing how personal history, ego, patience, and margin of "
            "safety matter far more than spreadsheet formulas when building lasting financial "
            "peace."
        ),
    },
    {
        "title": "Same as Ever",
        "slug": "same-as-ever",
        "author": "Morgan Housel",
        "genre": "self-help-productivity",
        "publisher_name": "Harriman House",
        "isbn": "9781804090039",
        "mrp": "599.00",
        "price": "465.00",
        "stock": 12,
        "publication_date": "2023-11-07",
        "page_count": 240,
        "fallback_description": (
            "Instead of predicting what will change next decade, Morgan Housel examines the "
            "unchanging truths of human optimism, fear, incentives, and storytelling across "
            "history."
        ),
    },
    # --- History & Biography (7) ---
    {
        "title": "India After Gandhi",
        "slug": "india-after-gandhi",
        "author": "Ramachandra Guha",
        "genre": "history-biography",
        "publisher_name": "Picador India",
        "isbn": "9780330505543",
        "mrp": "899.00",
        "price": "699.00",
        "stock": 18,
        "publication_date": "2008-06-01",
        "page_count": 900,
        "fallback_description": (
            "A magisterial narrative of the world's largest democracy from 1947 onward, tracing "
            "linguistic statehood, constitutional debates, economic shifts, and social movements "
            "with remarkable fairness."
        ),
    },
    {
        "title": "Gandhi Before India",
        "slug": "gandhi-before-india",
        "author": "Ramachandra Guha",
        "genre": "history-biography",
        "publisher_name": "Penguin India",
        "isbn": "9780143429647",
        "mrp": "799.00",
        "price": "599.00",
        "stock": 10,
        "publication_date": "2014-10-01",
        "page_count": 673,
        "fallback_description": (
            "Draws on freshly uncovered archives to trace Mohandas Gandhi's formative years in "
            "Porbandar, London, and South Africa, where satyagraha first took shape."
        ),
    },
    {
        "title": "The Anarchy",
        "slug": "the-anarchy",
        "author": "William Dalrymple",
        "genre": "history-biography",
        "publisher_name": "Bloomsbury Publishing",
        "isbn": "9781635573954",
        "mrp": "799.00",
        "price": "625.00",
        "stock": 15,
        "publication_date": "2019-09-10",
        "page_count": 576,
        "fallback_description": (
            "Gripping chronicle of how a single joint-stock trading company headquartered in a "
            "London office conquered the fractured Mughal Empire and ruled a subcontinent."
        ),
    },
    {
        "title": "White Mughals",
        "slug": "white-mughals",
        "author": "William Dalrymple",
        "genre": "history-biography",
        "publisher_name": "Penguin Books",
        "isbn": "9780142004128",
        "mrp": "699.00",
        "price": "529.00",
        "stock": 8,
        "publication_date": "2004-02-24",
        "page_count": 480,
        "fallback_description": (
            "Set in eighteenth-century Hyderabad, this true story of romance, diplomacy, and "
            "cultural exchange recovers a forgotten era before rigid colonial racial divides."
        ),
    },
    {
        "title": "Steve Jobs",
        "slug": "steve-jobs",
        "author": "Walter Isaacson",
        "genre": "history-biography",
        "publisher_name": "Simon & Schuster",
        "isbn": "9781451648539",
        "mrp": "799.00",
        "price": "599.00",
        "stock": 22,
        "publication_date": "2011-10-24",
        "page_count": 656,
        "fallback_description": (
            "Based on more than forty candid interviews, Walter Isaacson's authorized biography "
            "captures Steve Jobs's relentless perfectionism, design intuition, and impact on six "
            "creative industries."
        ),
    },
    {
        "title": "Leonardo da Vinci",
        "slug": "leonardo-da-vinci",
        "author": "Walter Isaacson",
        "genre": "history-biography",
        "publisher_name": "Simon & Schuster",
        "isbn": "9781501139154",
        "mrp": "899.00",
        "price": "695.00",
        "stock": 11,
        "publication_date": "2017-10-17",
        "page_count": 624,
        "fallback_description": (
            "Draws on thousands of pages from Leonardo's surviving notebooks to reveal how insatiable "
            "curiosity across anatomy, optics, and engineering fueled timeless masterpieces."
        ),
    },
    {
        "title": "Sapiens: A Brief History of Humankind",
        "slug": "sapiens-a-brief-history-of-humankind",
        "author": "Yuval Noah Harari",
        "genre": "history-biography",
        "publisher_name": "Harper",
        "isbn": "9780062316097",
        "mrp": "699.00",
        "price": "499.00",
        "stock": 29,
        "publication_date": "2015-02-10",
        "page_count": 464,
        "fallback_description": (
            "An expansive synthesis of human evolution tracing how shared myths, agriculture, "
            "money, and modern science enabled Homo sapiens to reshape life on Earth."
        ),
    },
    # --- Science & Cosmos (7) ---
    {
        "title": "Cosmos",
        "slug": "cosmos",
        "author": "Carl Sagan",
        "genre": "science-cosmos",
        "publisher_name": "Ballantine Books",
        "isbn": "9780345539434",
        "mrp": "599.00",
        "price": "449.00",
        "stock": 25,
        "publication_date": "2013-12-10",
        "page_count": 432,
        "fallback_description": (
            "Carl Sagan's luminous journey across fifteen billion years of cosmic evolution, weaving "
            "astronomy, ancient Alexandria, planetary exploration, and our fragile place among the "
            "stars."
        ),
    },
    {
        "title": "Pale Blue Dot",
        "slug": "pale-blue-dot",
        "author": "Carl Sagan",
        "genre": "science-cosmos",
        "publisher_name": "Ballantine Books",
        "isbn": "9780345376596",
        "mrp": "650.00",
        "price": "489.00",
        "stock": 3,
        "publication_date": "1997-09-09",
        "page_count": 429,
        "fallback_description": (
            "Inspired by Voyager 1's iconic photograph of Earth from four billion miles away, this "
            "sequel to Cosmos reflects on planetary stewardship and humanity's future in space."
        ),
    },
    {
        "title": "The Demon-Haunted World",
        "slug": "the-demon-haunted-world",
        "author": "Carl Sagan",
        "genre": "science-cosmos",
        "publisher_name": "Ballantine Books",
        "isbn": "9780345409461",
        "mrp": "599.00",
        "price": "459.00",
        "stock": 14,
        "publication_date": "1997-02-25",
        "page_count": 457,
        "fallback_description": (
            "A passionate defense of scientific literacy and critical thinking, equipped with Carl "
            "Sagan's famous baloney detection kit for navigating pseudoscience and misinformation."
        ),
    },
    {
        "title": "A Brief History of Time",
        "slug": "a-brief-history-of-time",
        "author": "Stephen Hawking",
        "genre": "science-cosmos",
        "publisher_name": "Bantam Books",
        "isbn": "9780553380163",
        "mrp": "499.00",
        "price": "379.00",
        "stock": 30,
        "publication_date": "1998-09-01",
        "page_count": 212,
        "fallback_description": (
            "Stephen Hawking's landmark guide to the Big Bang, black holes, spacetime curvature, "
            "and the quest for a unified theory of physics written for everyday readers."
        ),
    },
    {
        "title": "Brief Answers to the Big Questions",
        "slug": "brief-answers-to-the-big-questions",
        "author": "Stephen Hawking",
        "genre": "science-cosmos",
        "publisher_name": "Bantam Books",
        "isbn": "9781984819192",
        "mrp": "550.00",
        "price": "429.00",
        "stock": 17,
        "publication_date": "2018-10-16",
        "page_count": 256,
        "fallback_description": (
            "Stephen Hawking's final essays addressing ten profound questions—from time travel and "
            "artificial intelligence to humanity's long-term survival beyond Earth."
        ),
    },
    {
        "title": "The Emperor of All Maladies",
        "slug": "the-emperor-of-all-maladies",
        "author": "Siddhartha Mukherjee",
        "genre": "science-cosmos",
        "publisher_name": "Scribner",
        "isbn": "9781439170915",
        "mrp": "799.00",
        "price": "599.00",
        "stock": 12,
        "publication_date": "2011-08-09",
        "page_count": 592,
        "fallback_description": (
            "Pulitzer Prize-winning biography of cancer, spanning ancient Egyptian physicians to "
            "targeted molecular therapies with extraordinary narrative empathy and scientific rigor."
        ),
    },
    {
        "title": "The Gene: An Intimate History",
        "slug": "the-gene-an-intimate-history",
        "author": "Siddhartha Mukherjee",
        "genre": "science-cosmos",
        "publisher_name": "Scribner",
        "isbn": "9781476733500",
        "mrp": "799.00",
        "price": "619.00",
        "stock": 9,
        "publication_date": "2016-05-17",
        "page_count": 608,
        "fallback_description": (
            "Traces heredity from Gregor Mendel's pea garden to CRISPR gene editing, exploring both "
            "scientific breakthroughs and the ethical questions surrounding human identity."
        ),
    },
    # --- Business & Economics (7) ---
    {
        "title": "Fault Lines",
        "slug": "fault-lines",
        "author": "Raghuram Rajan",
        "genre": "business-economics",
        "publisher_name": "Princeton University Press",
        "isbn": "9780691146836",
        "mrp": "750.00",
        "price": "579.00",
        "stock": 11,
        "publication_date": "2010-05-24",
        "page_count": 272,
        "fallback_description": (
            "Financial Times Book of the Year examining the deep structural imbalances—income "
            "inequality, export-led imbalances, and easy credit—that triggered the 2008 global crisis."
        ),
    },
    {
        "title": "The Third Pillar",
        "slug": "the-third-pillar",
        "author": "Raghuram Rajan",
        "genre": "business-economics",
        "publisher_name": "Penguin Press",
        "isbn": "9780525558316",
        "mrp": "799.00",
        "price": "629.00",
        "stock": 14,
        "publication_date": "2019-02-26",
        "page_count": 464,
        "fallback_description": (
            "Argues that healthy societies rely on a triad of markets, the state, and local "
            "communities—and shows how restoring local civic balance counters economic alienation."
        ),
    },
    {
        "title": "I Do What I Do",
        "slug": "i-do-what-i-do",
        "author": "Raghuram Rajan",
        "genre": "business-economics",
        "publisher_name": "HarperCollins India",
        "isbn": "9789352770144",
        "mrp": "699.00",
        "price": "525.00",
        "stock": 19,
        "publication_date": "2017-09-04",
        "page_count": 328,
        "fallback_description": (
            "Selected speeches and essays from Raghuram Rajan's tenure at the Reserve Bank of "
            "India, offering candid insight into inflation targeting, banking cleanup, and financial "
            "inclusion."
        ),
    },
    {
        "title": "Thinking, Fast and Slow",
        "slug": "thinking-fast-and-slow",
        "author": "Daniel Kahneman",
        "genre": "business-economics",
        "publisher_name": "Farrar, Straus and Giroux",
        "isbn": "9780374533557",
        "mrp": "699.00",
        "price": "499.00",
        "stock": 27,
        "publication_date": "2013-04-02",
        "page_count": 499,
        "fallback_description": (
            "Synthesizes decades of behavioral research into the two modes of human thought—fast "
            "intuition and slow deliberation—illuminating cognitive biases in investing, policy, "
            "and daily choices."
        ),
    },
    {
        "title": "Noise: A Flaw in Human Judgment",
        "slug": "noise-a-flaw-in-human-judgment",
        "author": "Daniel Kahneman",
        "genre": "business-economics",
        "publisher_name": "Little, Brown Spark",
        "isbn": "9780316451406",
        "mrp": "799.00",
        "price": "625.00",
        "stock": 10,
        "publication_date": "2021-05-18",
        "page_count": 464,
        "fallback_description": (
            "Explores unwanted variability in professional judgments—from courts to medical "
            "clinics—and introduces practical decision-hygiene checklists to improve consistency."
        ),
    },
    {
        "title": "Good Economics for Hard Times",
        "slug": "good-economics-for-hard-times",
        "author": "Abhijit V. Banerjee",
        "genre": "business-economics",
        "publisher_name": "PublicAffairs",
        "isbn": "9781610399500",
        "mrp": "699.00",
        "price": "549.00",
        "stock": 13,
        "publication_date": "2019-11-12",
        "page_count": 416,
        "fallback_description": (
            "Nobel laureates Abhijit Banerjee and Esther Duflo apply rigorous empirical evidence to "
            "debates on migration, trade, automation, climate policy, and social safety nets."
        ),
    },
    {
        "title": "Poor Economics",
        "slug": "poor-economics",
        "author": "Abhijit V. Banerjee",
        "genre": "business-economics",
        "publisher_name": "PublicAffairs",
        "isbn": "9781610390934",
        "mrp": "599.00",
        "price": "449.00",
        "stock": 16,
        "publication_date": "2012-03-27",
        "page_count": 320,
        "fallback_description": (
            "Reimagines development economics through randomized field experiments across villages "
            "and urban neighborhoods, uncovering why small policy details transform health and "
            "education outcomes."
        ),
    },
    # --- Philosophy & Stoicism (7) ---
    {
        "title": "Meditations",
        "slug": "meditations-marcus-aurelius",
        "author": "Marcus Aurelius",
        "genre": "philosophy-stoicism",
        "publisher_name": "Modern Library",
        "isbn": "9780812968255",
        "mrp": "399.00",
        "price": "289.00",
        "stock": 31,
        "publication_date": "2003-05-06",
        "page_count": 256,
        "fallback_description": (
            "Gregory Hays's crisp translation of Marcus Aurelius's private Stoic notebooks—timeless "
            "reminders on equanimity, civic responsibility, and mastering one's own mind amidst "
            "turmoil."
        ),
    },
    {
        "title": "Man's Search for Meaning",
        "slug": "mans-search-for-meaning",
        "author": "Viktor E. Frankl",
        "genre": "philosophy-stoicism",
        "publisher_name": "Beacon Press",
        "isbn": "9780807014295",
        "mrp": "399.00",
        "price": "275.00",
        "stock": 28,
        "publication_date": "2006-06-01",
        "page_count": 184,
        "fallback_description": (
            "Part memoir, part psychological treatise, Viktor Frankl recounts surviving Nazi "
            "concentration camps and introduces logotherapy—showing how purpose sustains human "
            "dignity."
        ),
    },
    {
        "title": "The Obstacle Is the Way",
        "slug": "the-obstacle-is-the-way",
        "author": "Ryan Holiday",
        "genre": "philosophy-stoicism",
        "publisher_name": "Portfolio",
        "isbn": "9781591846352",
        "mrp": "499.00",
        "price": "369.00",
        "stock": 21,
        "publication_date": "2014-05-01",
        "page_count": 224,
        "fallback_description": (
            "Distills Stoic wisdom from Marcus Aurelius and Epictetus into a clear three-part "
            "discipline of perception, action, and will for turning adversity into creative "
            "momentum."
        ),
    },
    {
        "title": "Ego Is the Enemy",
        "slug": "ego-is-the-enemy",
        "author": "Ryan Holiday",
        "genre": "philosophy-stoicism",
        "publisher_name": "Portfolio",
        "isbn": "9781591847816",
        "mrp": "499.00",
        "price": "375.00",
        "stock": 18,
        "publication_date": "2016-06-14",
        "page_count": 256,
        "fallback_description": (
            "Draws on historical figures across literature, sport, and statecraft to show how "
            "arrogance derails ambition—and how humility sustains lifelong mastery."
        ),
    },
    {
        "title": "Stillness Is the Key",
        "slug": "stillness-is-the-key",
        "author": "Ryan Holiday",
        "genre": "philosophy-stoicism",
        "publisher_name": "Portfolio",
        "isbn": "9780525538585",
        "mrp": "550.00",
        "price": "419.00",
        "stock": 15,
        "publication_date": "2019-10-01",
        "page_count": 288,
        "fallback_description": (
            "Explores the convergence of Stoicism, Buddhism, and contemplative practice around "
            "cultivating mental, spiritual, and physical stillness amid modern noise."
        ),
    },
    {
        "title": "Courage Is Calling",
        "slug": "courage-is-calling",
        "author": "Ryan Holiday",
        "genre": "philosophy-stoicism",
        "publisher_name": "Portfolio",
        "isbn": "9780593191675",
        "mrp": "599.00",
        "price": "449.00",
        "stock": 4,
        "publication_date": "2021-09-28",
        "page_count": 304,
        "fallback_description": (
            "The opening volume of Ryan Holiday's Stoic Virtues series examining how moral and "
            "physical courage overcomes fear, complacency, and hesitation."
        ),
    },
    {
        "title": "Letters from a Stoic",
        "slug": "letters-from-a-stoic",
        "author": "Seneca",
        "genre": "philosophy-stoicism",
        "publisher_name": "Penguin Classics",
        "isbn": "9780140442106",
        "mrp": "425.00",
        "price": "319.00",
        "stock": 19,
        "publication_date": "2004-06-29",
        "page_count": 256,
        "fallback_description": (
            "Seneca's intimate letters to Lucilius blend practical counsel on friendship, reading "
            "deeply, and using time wisely with serene meditations on mortality."
        ),
    },
    # --- Mystery & Thrillers (7) ---
    {
        "title": "Murder on the Orient Express",
        "slug": "murder-on-the-orient-express",
        "author": "Agatha Christie",
        "genre": "mystery-thrillers",
        "publisher_name": "William Morrow",
        "isbn": "9780062693662",
        "mrp": "399.00",
        "price": "299.00",
        "stock": 26,
        "publication_date": "2017-09-19",
        "page_count": 274,
        "fallback_description": (
            "Snowbound aboard a luxury trans-European sleeper train, Hercule Poirot must unravel "
            "a locked-compartment murder among twelve passengers hiding tightly interwoven secrets."
        ),
    },
    {
        "title": "And Then There Were None",
        "slug": "and-then-there-were-none",
        "author": "Agatha Christie",
        "genre": "mystery-thrillers",
        "publisher_name": "William Morrow",
        "isbn": "9780062073488",
        "mrp": "399.00",
        "price": "289.00",
        "stock": 23,
        "publication_date": "2011-03-29",
        "page_count": 272,
        "fallback_description": (
            "Ten strangers lured to an isolated coastal mansion face a chilling nursery-rhyme "
            "reckoning in Agatha Christie's most suspenseful locked-island puzzle."
        ),
    },
    {
        "title": "The Murder of Roger Ackroyd",
        "slug": "the-murder-of-roger-ackroyd",
        "author": "Agatha Christie",
        "genre": "mystery-thrillers",
        "publisher_name": "William Morrow",
        "isbn": "9780062073563",
        "mrp": "399.00",
        "price": "295.00",
        "stock": 17,
        "publication_date": "2011-05-03",
        "page_count": 312,
        "fallback_description": (
            "Retired in the quiet English village of King's Abbot, Hercule Poirot investigates a "
            "wealthy squire's murder in a classic celebrated for its audacious narrative twist."
        ),
    },
    {
        "title": "The Adventures of Sherlock Holmes",
        "slug": "the-adventures-of-sherlock-holmes",
        "author": "Arthur Conan Doyle",
        "genre": "mystery-thrillers",
        "publisher_name": "Penguin Classics",
        "isbn": "9780140437713",
        "mrp": "350.00",
        "price": "259.00",
        "stock": 24,
        "publication_date": "2007-08-30",
        "page_count": 336,
        "fallback_description": (
            "Twelve iconic Victorian mysteries—including A Scandal in Bohemia and The Speckled "
            "Band—showcasing Sherlock Holmes's forensic observation and Dr. Watson's vivid "
            "storytelling."
        ),
    },
    {
        "title": "The Hound of the Baskervilles",
        "slug": "the-hound-of-the-baskervilles",
        "author": "Arthur Conan Doyle",
        "genre": "mystery-thrillers",
        "publisher_name": "Penguin Classics",
        "isbn": "9780140437867",
        "mrp": "325.00",
        "price": "249.00",
        "stock": 19,
        "publication_date": "2003-04-29",
        "page_count": 240,
        "fallback_description": (
            "Across the mist-shrouded Dartmoor bog, Sherlock Holmes confronts an ancestral curse "
            "and a spectral hound to protect the heir of Baskerville Hall."
        ),
    },
    {
        "title": "The Girl with the Dragon Tattoo",
        "slug": "the-girl-with-the-dragon-tattoo",
        "author": "Stieg Larsson",
        "genre": "mystery-thrillers",
        "publisher_name": "Vintage Crime",
        "isbn": "9780307949486",
        "mrp": "599.00",
        "price": "449.00",
        "stock": 15,
        "publication_date": "2011-09-13",
        "page_count": 672,
        "fallback_description": (
            "Disgraced journalist Mikael Blomkvist and brilliant hacker Lisbeth Salander uncover "
            "a forty-year disappearance buried deep inside a powerful Swedish industrial dynasty."
        ),
    },
    {
        "title": "The Girl Who Played with Fire",
        "slug": "the-girl-who-played-with-fire",
        "author": "Stieg Larsson",
        "genre": "mystery-thrillers",
        "publisher_name": "Vintage Crime",
        "isbn": "9780307949493",
        "mrp": "599.00",
        "price": "459.00",
        "stock": 12,
        "publication_date": "2011-09-13",
        "page_count": 724,
        "fallback_description": (
            "When two Millennium investigators are murdered before publishing an explosive exposé, "
            "Lisbeth Salander becomes Sweden's most wanted fugitive in a relentless thriller."
        ),
    },
    # --- Design & Creativity (7) ---
    {
        "title": "The Design of Everyday Things",
        "slug": "the-design-of-everyday-things",
        "author": "Don Norman",
        "genre": "design-creativity",
        "publisher_name": "Basic Books",
        "isbn": "9780465050659",
        "mrp": "699.00",
        "price": "549.00",
        "stock": 22,
        "publication_date": "2013-11-05",
        "page_count": 368,
        "fallback_description": (
            "The essential primer on affordances, signifiers, conceptual models, and error-tolerant "
            "interfaces. Reveals why frustrating objects reflect poor design rather than human "
            "error."
        ),
    },
    {
        "title": "Emotional Design",
        "slug": "emotional-design",
        "author": "Don Norman",
        "genre": "design-creativity",
        "publisher_name": "Basic Books",
        "isbn": "9780465051366",
        "mrp": "650.00",
        "price": "499.00",
        "stock": 14,
        "publication_date": "2005-03-07",
        "page_count": 272,
        "fallback_description": (
            "Explores visceral, behavioral, and reflective levels of design—demonstrating why "
            "warmth, delight, and craftsmanship make functional tools genuinely memorable."
        ),
    },
    {
        "title": "Living with Complexity",
        "slug": "living-with-complexity",
        "author": "Don Norman",
        "genre": "design-creativity",
        "publisher_name": "MIT Press",
        "isbn": "9780262528948",
        "mrp": "699.00",
        "price": "539.00",
        "stock": 3,
        "publication_date": "2016-03-11",
        "page_count": 312,
        "fallback_description": (
            "Argues that modern life demands rich capabilities rather than artificial minimalism, "
            "and shows how thoughtful structure tames complexity into understandable systems."
        ),
    },
    {
        "title": "Steal Like an Artist",
        "slug": "steal-like-an-artist",
        "author": "Austin Kleon",
        "genre": "design-creativity",
        "publisher_name": "Workman Publishing",
        "isbn": "9780761169253",
        "mrp": "450.00",
        "price": "329.00",
        "stock": 27,
        "publication_date": "2012-02-28",
        "page_count": 160,
        "fallback_description": (
            "Ten illustrated principles encouraging makers to study creative lineages, keep an "
            "analog workspace, embrace side projects, and synthesize influences into an original "
            "voice."
        ),
    },
    {
        "title": "Show Your Work!",
        "slug": "show-your-work",
        "author": "Austin Kleon",
        "genre": "design-creativity",
        "publisher_name": "Workman Publishing",
        "isbn": "9780761178972",
        "mrp": "450.00",
        "price": "339.00",
        "stock": 20,
        "publication_date": "2014-03-06",
        "page_count": 224,
        "fallback_description": (
            "A generous alternative to self-promotion, showing designers, writers, and engineers "
            "how documenting daily process naturally attracts peers, feedback, and opportunities."
        ),
    },
    {
        "title": "Keep Going",
        "slug": "keep-going",
        "author": "Austin Kleon",
        "genre": "design-creativity",
        "publisher_name": "Workman Publishing",
        "isbn": "9781523506644",
        "mrp": "450.00",
        "price": "345.00",
        "stock": 16,
        "publication_date": "2019-04-02",
        "page_count": 224,
        "fallback_description": (
            "Ten grounded habits for staying curious and creatively steady through good seasons "
            "and dry spells—from protecting daily studio rhythms to walking without headphones."
        ),
    },
    {
        "title": "Don't Make Me Think",
        "slug": "dont-make-me-think",
        "author": "Steve Krug",
        "genre": "design-creativity",
        "publisher_name": "New Riders",
        "isbn": "9780321965516",
        "mrp": "899.00",
        "price": "699.00",
        "stock": 18,
        "publication_date": "2014-01-03",
        "page_count": 216,
        "fallback_description": (
            "Witty, field-tested guide to self-evident web navigation, visual hierarchy, mobile "
            "usability, and practical hallway user testing that teams can run in a single morning."
        ),
    },
]

DEMO_USERS: list[dict[str, Any]] = [
    {
        "username": "admin",
        "email": "admin@booksystem.local",
        "password": "Admin@12345",
        "first_name": "Archival",
        "last_name": "Admin",
        "role": "ADMIN",
        "is_staff": True,
        "is_superuser": True,
        "annual_reading_goal": 24,
        "favorite_genres": ["software-engineering", "history-biography", "design-creativity"],
        "addresses": [
            {
                "label": "Office",
                "recipient_name": "Archival Admin",
                "phone_number": "9820011223",
                "address_line": "14 Church Street Bookshop Annex, Indiranagar",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560038",
                "is_default": True,
            },
        ],
    },
    {
        "username": "reader",
        "email": "reader@booksystem.local",
        "password": "Reader@12345",
        "first_name": "Aarav",
        "last_name": "Kulkarni",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 24,
        "favorite_genres": ["software-engineering", "indian-literature", "science-cosmos"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9845012345",
                "address_line": "42 Maple Residency, 12th Main Road, Koramangala",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560034",
                "is_default": True,
            },
            {
                "label": "Office",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9845012345",
                "address_line": "Floor 5, Banyan Tech Park, Outer Ring Road",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560103",
                "is_default": False,
            },
            {
                "label": "Parents Home",
                "recipient_name": "Suhas Kulkarni",
                "phone_number": "9822045678",
                "address_line": "18 Bhandarkar Road, Deccan Gymkhana",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411004",
                "is_default": False,
            },
        ],
    },
    {
        "username": "priya_sharma",
        "email": "priya.sharma@example.in",
        "password": "Reader@12345",
        "first_name": "Priya",
        "last_name": "Sharma",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 30,
        "favorite_genres": ["indian-literature", "history-biography", "mystery-thrillers"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Priya Sharma",
                "phone_number": "9819023456",
                "address_line": "704 Sea Breeze Apartments, Pali Hill, Bandra West",
                "city": "Mumbai",
                "state": "Maharashtra",
                "pincode": "400050",
                "is_default": True,
            },
            {
                "label": "Office",
                "recipient_name": "Priya Sharma",
                "phone_number": "9819023456",
                "address_line": "Unit 12B, Peninsula Corporate Park, Lower Parel",
                "city": "Mumbai",
                "state": "Maharashtra",
                "pincode": "400013",
                "is_default": False,
            },
        ],
    },
    {
        "username": "rohan_iyer",
        "email": "rohan.iyer@example.in",
        "password": "Reader@12345",
        "first_name": "Rohan",
        "last_name": "Iyer",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 18,
        "favorite_genres": ["software-engineering", "design-creativity", "self-help-productivity"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Rohan Iyer",
                "phone_number": "9880134567",
                "address_line": "29 Sandalwood Lane, Malleshwaram",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pincode": "560003",
                "is_default": True,
            },
        ],
    },
    {
        "username": "ananya_nair",
        "email": "ananya.nair@example.in",
        "password": "Reader@12345",
        "first_name": "Ananya",
        "last_name": "Nair",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 36,
        "favorite_genres": ["science-cosmos", "philosophy-stoicism", "indian-literature"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Ananya Nair",
                "phone_number": "9847045678",
                "address_line": "11 Panampilly Nagar Avenue, Near Central Park",
                "city": "Kochi",
                "state": "Kerala",
                "pincode": "682036",
                "is_default": True,
            },
            {
                "label": "Hostel",
                "recipient_name": "Ananya Nair",
                "phone_number": "9847045678",
                "address_line": "Room 214, Godavari Hostel, IIT Madras Campus",
                "city": "Chennai",
                "state": "Tamil Nadu",
                "pincode": "600036",
                "is_default": False,
            },
        ],
    },
    {
        "username": "vikram_deshmukh",
        "email": "vikram.deshmukh@example.in",
        "password": "Reader@12345",
        "first_name": "Vikram",
        "last_name": "Deshmukh",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 15,
        "favorite_genres": ["competitive-examinations", "history-biography", "business-economics"],
        "addresses": [
            {
                "label": "Hostel",
                "recipient_name": "Vikram Deshmukh",
                "phone_number": "9823056789",
                "address_line": "Room 18, Sadashiv Peth Study Residence",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411030",
                "is_default": True,
            },
        ],
    },
    {
        "username": "meera_joshi",
        "email": "meera.joshi@example.in",
        "password": "Reader@12345",
        "first_name": "Meera",
        "last_name": "Joshi",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 42,
        "favorite_genres": ["competitive-examinations", "indian-literature", "philosophy-stoicism"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Meera Joshi",
                "phone_number": "9811067890",
                "address_line": "B 44 Old Rajinder Nagar, Near Metro Gate",
                "city": "New Delhi",
                "state": "Delhi",
                "pincode": "110060",
                "is_default": True,
            },
            {
                "label": "Office",
                "recipient_name": "Meera Joshi",
                "phone_number": "9811067890",
                "address_line": "3rd Floor, Sansad Marg Research Wing",
                "city": "New Delhi",
                "state": "Delhi",
                "pincode": "110001",
                "is_default": False,
            },
        ],
    },
    {
        "username": "kabir_mehta",
        "email": "kabir.mehta@example.in",
        "password": "Reader@12345",
        "first_name": "Kabir",
        "last_name": "Mehta",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 20,
        "favorite_genres": ["business-economics", "self-help-productivity", "software-engineering"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Kabir Mehta",
                "phone_number": "9825078901",
                "address_line": "24 Gulmohar Park Society, Satellite Road",
                "city": "Ahmedabad",
                "state": "Gujarat",
                "pincode": "380015",
                "is_default": True,
            },
        ],
    },
    {
        "username": "divya_krishnan",
        "email": "divya.krishnan@example.in",
        "password": "Reader@12345",
        "first_name": "Divya",
        "last_name": "Krishnan",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 28,
        "favorite_genres": ["design-creativity", "mystery-thrillers", "science-cosmos"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Divya Krishnan",
                "phone_number": "9840089012",
                "address_line": "8 Besant Avenue, Adyar",
                "city": "Chennai",
                "state": "Tamil Nadu",
                "pincode": "600020",
                "is_default": True,
            },
        ],
    },
    {
        "username": "siddharth_verma",
        "email": "siddharth.verma@example.in",
        "password": "Reader@12345",
        "first_name": "Siddharth",
        "last_name": "Verma",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 12,
        "favorite_genres": ["mystery-thrillers", "history-biography", "business-economics"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Siddharth Verma",
                "phone_number": "9849090123",
                "address_line": "Plot 76 Jubilee Hills Road No 10",
                "city": "Hyderabad",
                "state": "Telangana",
                "pincode": "500033",
                "is_default": True,
            },
        ],
    },
    {
        "username": "tanvi_bhat",
        "email": "tanvi.bhat@example.in",
        "password": "Reader@12345",
        "first_name": "Tanvi",
        "last_name": "Bhat",
        "role": "CUSTOMER",
        "is_staff": False,
        "is_superuser": False,
        "annual_reading_goal": 50,
        "favorite_genres": ["philosophy-stoicism", "indian-literature", "self-help-productivity"],
        "addresses": [
            {
                "label": "Home",
                "recipient_name": "Tanvi Bhat",
                "phone_number": "9830091234",
                "address_line": "51 Southern Avenue, Lake Gardens",
                "city": "Kolkata",
                "state": "West Bengal",
                "pincode": "700029",
                "is_default": True,
            },
        ],
    },
]

# Genre-tailored authentic review templates (all strictly 15..220 characters).
GENRE_REVIEW_TEMPLATES: dict[str, list[tuple[int, str]]] = {
    "software-engineering": [
        (5, "Every chapter in {title} clarifies trade-offs that usually take years of production incidents to learn."),
        (5, "Kept a notebook beside {title} all week; {author}'s concrete examples apply directly to our backend services."),
        (4, "Dense, rigorous engineering craft. {title} stays permanently within arm's reach on my desk."),
        (5, "Recommended {title} to our whole team after finishing chapter three—clear patterns without fluff."),
        (4, "Thoughtful systems perspective by {author}; well worth rereading before designing a new service."),
    ],
    "indian-literature": [
        (5, "Warm, unhurried storytelling. {title} feels like stepping into a quiet verandah after monsoon rain."),
        (5, "{author}'s prose in {title} lingers long after the final page—humane, vivid, and deeply moving."),
        (4, "Rich characters and subtle emotional shifts make {title} a rewarding weekend reread."),
        (5, "A remarkable portrait of family and memory; {title} belongs on every Indian fiction shelf."),
        (4, "Lyrical pacing and memorable dialogue throughout {title}. Truly enjoyed every chapter."),
    ],
    "competitive-examinations": [
        (5, "Well-structured chapters and crisp revision tables make {title} indispensable for daily exam prep."),
        (5, "Used {title} alongside mock tests for three months—helped sharpen accuracy and conceptual clarity."),
        (4, "Comprehensive syllabus coverage by {author}; highlight key articles on your second pass."),
        (5, "Clean layout and reliable explanations. {title} saves hours of hunting across scattered notes."),
        (4, "Solid practice foundation for UPSC and state PSC aspirants—best revised in focused weekly blocks."),
    ],
    "self-help-productivity": [
        (5, "Actionable without hype. The practical frameworks in {title} actually stick in a busy workweek."),
        (4, "{author} backs every habit principle in {title} with grounded examples rather than empty slogans."),
        (5, "Helped me carve out uninterrupted morning reading hours within the very first week."),
        (4, "Concise chapters and memorable takeaways. {title} pairs neatly with my annual reading tracker."),
        (5, "Clear, calm writing by {author} that makes you rethink how you spend attention each day."),
    ],
    "history-biography": [
        (5, "Meticulously researched yet reads like gripping fiction. {title} brings archival details alive."),
        (5, "{author} balances sweeping historical context with vivid human portraits throughout {title}."),
        (4, "Substantial volume worth savoring slowly; the footnotes and primary sources in {title} are stellar."),
        (5, "Changed how I understand the era completely. {title} is narrative history at its finest."),
        (4, "Engaging pacing from start to finish—an absorbing biography I kept recommending to friends."),
    ],
    "science-cosmos": [
        (5, "Turns intricate physics and biology into pure wonder. {title} makes complex ideas crystal clear."),
        (5, "{author}'s gift for analogy shines in {title}; deeply inspiring for curious readers."),
        (4, "Rewarding balance of scientific rigor and storytelling. Finished {title} in four late-night sittings."),
        (5, "Made me look up at the night sky differently—{title} is timeless popular science writing."),
        (4, "Thought-provoking chapters that invite slow reading and plenty of margin notes."),
    ],
    "business-economics": [
        (5, "Sharp empirical analysis without jargon. {title} explains real-world policy with remarkable clarity."),
        (4, "Rich data and memorable case studies make {title} essential reading for decision-makers."),
        (5, "{author} challenges conventional wisdom in {title} using clear evidence and balanced reasoning."),
        (4, "Insightful framework for spotting hidden biases in markets, hiring, and everyday planning."),
        (5, "One of the clearest economics books I have read—practical lessons on every second page."),
    ],
    "philosophy-stoicism": [
        (5, "Short, luminous passages in {title} offer calm perspective whenever the week feels overwhelming."),
        (5, "A bedside companion I revisit often. {author}'s reflections on resilience feel remarkably modern."),
        (4, "Grounds ancient ethical thought in ordinary daily dilemmas—concise and deeply reassuring."),
        (5, "{title} rewards slow morning reading; a single page sparks reflection for the entire day."),
        (4, "Clear, steady prose without preachiness. Worth keeping on the nightstand year-round."),
    ],
    "mystery-thrillers": [
        (5, "Ingenious plotting right to the final reveal. {title} kept me guessing until the last chapter."),
        (4, "Crisp dialogue, atmospheric clues, and classic detective pacing—finished {title} in one sitting."),
        (5, "{author} plants every clue fairly in plain sight yet the ending still caught me off guard."),
        (5, "Tense, sharp, and endlessly entertaining. {title} is pure page-turning craftsmanship."),
        (4, "Gripping mystery with memorable suspects and tight pacing throughout."),
    ],
    "design-creativity": [
        (5, "Transformed how I spot usability friction in everyday apps and spaces. {title} is timeless."),
        (5, "Quick, inspiring read packed with sharp visual lessons—{author} cuts straight to the craft."),
        (4, "Practical principles you notice immediately when sketching interfaces or organizing workflows."),
        (5, "Keep {title} nearby whenever creative block hits; refreshing, grounded, and generous."),
        (4, "Clever examples that stay with you long after closing {title}. Great gift for makers."),
    ],
}

OPENLIBRARY_BOOKS_URL = "https://openlibrary.org/api/books"
OPENLIBRARY_SEARCH_URL = "https://openlibrary.org/search.json"


def _clean_text(raw: str) -> str:
    """Normalize whitespace and strip markdown links/URLs from external text."""
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", str(raw or ""))
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _fetch_json(url: str, timeout: int) -> dict[str, Any] | None:
    """Perform a polite GET request returning parsed JSON or None on failure."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def _cover_exists(url: str, timeout: int) -> bool:
    """Verify via HEAD that an Open Library cover URL resolves to a real image."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            clen = int(resp.headers.get("Content-Length") or "0")
            return resp.status == 200 and "image" in ctype and (clen == 0 or clen > 800)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return False


def _fetch_openlibrary_batch(isbns: list[str], timeout: int) -> dict[str, dict[str, Any]]:
    """Fetch book metadata and details in parallel chunks from Open Library /api/books."""
    chunks = [isbns[idx : idx + 15] for idx in range(0, len(isbns), 15)]

    def fetch_chunk(chunk: list[str], jscmd: str) -> dict[str, Any]:
        bibkeys = ",".join(f"ISBN:{isbn}" for isbn in chunk)
        query = urllib.parse.urlencode(
            {"bibkeys": bibkeys, "format": "json", "jscmd": jscmd}
        )
        return _fetch_json(f"{OPENLIBRARY_BOOKS_URL}?{query}", timeout=timeout) or {}

    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        data_futures = [pool.submit(fetch_chunk, c, "data") for c in chunks]
        detail_futures = [pool.submit(fetch_chunk, c, "details") for c in chunks]
        data_payloads = [f.result() for f in data_futures]
        detail_payloads = [f.result() for f in detail_futures]

    for payload in data_payloads:
        for key, entry in payload.items():
            isbn = key.replace("ISBN:", "").strip()
            if isinstance(entry, dict):
                results[isbn] = dict(entry)

    for payload in detail_payloads:
        for key, entry in payload.items():
            isbn = key.replace("ISBN:", "").strip()
            if isinstance(entry, dict):
                det = entry.get("details") or {}
                slot = results.setdefault(isbn, {})
                slot["_details"] = det
    return results


def _fetch_openlibrary_search_fallback(
    isbn: str,
    title: str,
    author: str,
    timeout: int,
) -> dict[str, Any] | None:
    """Query Open Library search API by ISBN, falling back to title+author."""
    params = urllib.parse.urlencode(
        {
            "isbn": isbn,
            "fields": "key,title,number_of_pages_median,cover_i,first_sentence",
            "limit": 1,
        }
    )
    data = _fetch_json(f"{OPENLIBRARY_SEARCH_URL}?{params}", timeout=timeout)
    docs = (data or {}).get("docs") or []
    if docs:
        return docs[0]

    params = urllib.parse.urlencode(
        {
            "title": title,
            "author": author,
            "fields": "key,title,number_of_pages_median,cover_i,first_sentence",
            "limit": 1,
        }
    )
    data = _fetch_json(f"{OPENLIBRARY_SEARCH_URL}?{params}", timeout=timeout)
    docs = (data or {}).get("docs") or []
    return docs[0] if docs else None


def _clean_ol_description(raw_desc: Any) -> str:
    """Normalize and validate an Open Library description value."""
    if isinstance(raw_desc, dict):
        raw_desc = raw_desc.get("value", "")
    if not isinstance(raw_desc, str):
        return ""
    cleaned = re.split(r"\s*(?:\(\[[^\]]+\]|\n\s*--|\*\s*\[)", raw_desc)[0]
    cleaned = _clean_text(cleaned)
    if len(cleaned) < 80 or "<" in cleaned or ">" in cleaned:
        return ""
    if len(cleaned) > 700:
        sentence_cut = cleaned[:700].rfind(". ")
        if sentence_cut >= 200:
            cleaned = cleaned[: sentence_cut + 1]
        else:
            cleaned = cleaned[:697].rstrip() + "..."
    return cleaned


def _fetch_work_description(work_key: str, timeout: int) -> str:
    """Fetch a clean work description from Open Library /works/{id}.json if available."""
    if not work_key or not work_key.startswith("/works/"):
        return ""
    data = _fetch_json(f"https://openlibrary.org{work_key}.json", timeout=timeout)
    if not data:
        return ""
    return _clean_ol_description(data.get("description"))


def _download_and_save_cover(
    url: str,
    isbn: str,
    covers_dir: Path,
    timeout: int,
) -> str:
    """Download an Open Library cover, verify via Pillow, save locally, and return static URL."""
    target_url = url if "?" in url else f"{url}?default=false"
    req = urllib.request.Request(target_url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return ""
            raw = resp.read()
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return ""

    if len(raw) <= 1000:
        return ""

    try:
        with Image.open(BytesIO(raw)) as img:
            img_format = (img.format or "").upper()
            width, height = img.size
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        return ""

    ext_map = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}
    ext = ext_map.get(img_format)
    if not ext or width < 80 or height < 100:
        return ""

    covers_dir.mkdir(parents=True, exist_ok=True)
    for stale_ext in ext_map.values():
        stale_path = covers_dir / f"{isbn}{stale_ext}"
        if stale_ext != ext and stale_path.exists():
            stale_path.unlink()

    filename = f"{isbn}{ext}"
    (covers_dir / filename).write_bytes(raw)
    return f"/static/images/covers/{filename}"


def _enrich_book_record(
    spec: dict[str, Any],
    ol_batch: dict[str, dict[str, Any]],
    genres_by_slug: dict[str, dict[str, str]],
    *,
    covers_dir: Path,
    skip_network: bool,
    timeout: int,
) -> dict[str, Any]:
    """Merge curated book spec with Open Library metadata and local/SVG cover fallback."""
    isbn = validate_isbn13(spec["isbn"])
    title = validate_book_title(spec["title"])
    author = validate_person_name(spec["author"])
    genre_slug = spec["genre"]
    genre_name = genres_by_slug[genre_slug]["name"]
    mrp = validate_positive_price(spec["mrp"])
    price = validate_positive_price(spec["price"])
    if mrp < price:
        mrp = price
    stock = validate_non_negative_stock(spec["stock"])

    page_count = int(spec["page_count"])
    publisher_name = spec["publisher_name"]
    description = spec["fallback_description"]
    cover_url = ""

    if not skip_network:
        ol_entry = ol_batch.get(isbn, {})
        details = ol_entry.get("_details") or {}

        ol_pages = ol_entry.get("number_of_pages") or details.get("number_of_pages")
        if isinstance(ol_pages, int) and 20 <= ol_pages <= 5000:
            page_count = ol_pages

        ol_publishers = ol_entry.get("publishers") or []
        if ol_publishers and isinstance(ol_publishers[0], dict):
            pub_name = _clean_text(ol_publishers[0].get("name", ""))
            if 2 <= len(pub_name) <= 120:
                publisher_name = pub_name

        ol_cover = ol_entry.get("cover") or {}
        candidate_cover = ol_cover.get("large") or ol_cover.get("medium") or ""
        if not candidate_cover and details.get("covers"):
            cover_id = details["covers"][0]
            if isinstance(cover_id, int) and cover_id > 0:
                candidate_cover = f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg"

        work_key = ""
        works = details.get("works") or []
        if works and isinstance(works[0], dict):
            work_key = works[0].get("key", "")

        detail_desc = _clean_ol_description(details.get("description"))
        if detail_desc:
            description = detail_desc

        if not candidate_cover or not work_key or not ol_pages:
            search_doc = _fetch_openlibrary_search_fallback(isbn, title, author, timeout=timeout)
            if search_doc:
                if not ol_pages:
                    median_pages = search_doc.get("number_of_pages_median")
                    if isinstance(median_pages, int) and 20 <= median_pages <= 5000:
                        page_count = median_pages
                if not candidate_cover and search_doc.get("cover_i"):
                    candidate_cover = f"https://covers.openlibrary.org/b/id/{search_doc['cover_i']}-L.jpg"
                if not work_key and search_doc.get("key"):
                    work_key = search_doc["key"]

        if not detail_desc and work_key:
            work_desc = _fetch_work_description(work_key, timeout=timeout)
            if work_desc:
                description = work_desc

        if candidate_cover:
            cover_url = _download_and_save_cover(candidate_cover, isbn, covers_dir, timeout=timeout)
        if not cover_url:
            isbn_cover = f"https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg"
            cover_url = _download_and_save_cover(isbn_cover, isbn, covers_dir, timeout=timeout)
        if not cover_url:
            for existing_ext in (".jpg", ".png", ".webp"):
                if (covers_dir / f"{isbn}{existing_ext}").exists():
                    cover_url = f"/static/images/covers/{isbn}{existing_ext}"
                    break

    if not cover_url:
        cover_url = build_book_cover_data_uri(
            title=title,
            author_name=author,
            genre_slug=genre_slug,
            genre_name=genre_name,
            isbn=isbn,
        )

    validated_page_count = validate_page_count(page_count)
    validated_description = validate_book_description(description)

    return {
        "title": title,
        "slug": spec["slug"],
        "author": author,
        "genre": genre_slug,
        "publisher_name": publisher_name,
        "isbn": isbn,
        "mrp": f"{mrp:.2f}",
        "price": f"{price:.2f}",
        "stock": stock,
        "publication_date": spec["publication_date"],
        "language": "English",
        "page_count": validated_page_count,
        "description": validated_description,
        "cover_url": cover_url,
    }


def _build_reviews(books: list[dict[str, Any]], users: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Generate 2-5 authentic, topic-matched reviews for every single book."""
    reviewer_emails = [u["email"] for u in users if u["role"] == "CUSTOMER"]
    reviews: list[dict[str, Any]] = []

    for book_idx, book in enumerate(books):
        templates = GENRE_REVIEW_TEMPLATES[book["genre"]]
        review_count = 2 + (book_idx % 4)  # Deterministic 2, 3, 4, or 5 reviews per book
        for rev_offset in range(review_count):
            user_email = reviewer_emails[(book_idx + rev_offset) % len(reviewer_emails)]
            raw_rating, template = templates[(book_idx + rev_offset) % len(templates)]
            # Mix in occasional 3-star nuanced rating while keeping average strong
            rating = 3 if (book_idx % 9 == 4 and rev_offset == review_count - 1) else raw_rating
            rating = validate_rating(rating)

            comment = template.format(title=book["title"], author=book["author"])
            if len(comment) > 220:
                comment = template.format(title="this book", author=book["author"])
            if len(comment) > 220:
                comment = comment[:217].rstrip() + "..."
            comment = validate_review_comment(comment)
            if not (15 <= len(comment) <= 220):
                raise ValueError(f"Review length out of 15..220 range: {len(comment)} for {book['slug']}")

            reviews.append(
                {
                    "user_email": user_email,
                    "book_slug": book["slug"],
                    "rating": rating,
                    "comment": comment,
                    "days_ago": 3 + ((book_idx * 3 + rev_offset * 5) % 85),
                }
            )
    return reviews


def _build_reading_and_wishlists(
    books: list[dict[str, Any]],
    users: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Generate rich ReadingList (WANT_TO_READ, READING, COMPLETED) and Wishlist entries."""
    reading_entries: list[dict[str, Any]] = []
    wishlists: list[dict[str, Any]] = []
    books_by_genre: dict[str, list[dict[str, Any]]] = {}
    for book in books:
        books_by_genre.setdefault(book["genre"], []).append(book)

    for user_idx, user in enumerate(users):
        if user["role"] == "ADMIN":
            # Give admin a compact reading shelf too
            admin_picks = [books[0], books[28], books[63], books[35]]
            for pos, book in enumerate(admin_picks):
                status = "COMPLETED" if pos < 2 else "READING"
                reading_entries.append(
                    {
                        "user_email": user["email"],
                        "book_slug": book["slug"],
                        "status": status,
                        "completed_month": 2 + pos * 3 if status == "COMPLETED" else None,
                        "completed_day": 14 if status == "COMPLETED" else None,
                    }
                )
            continue

        # Build personalized pool prioritizing user's favorite genres
        fav_pool: list[dict[str, Any]] = []
        for g_slug in user["favorite_genres"]:
            fav_pool.extend(books_by_genre.get(g_slug, []))
        other_pool = [b for b in books if b["genre"] not in user["favorite_genres"]]
        ordered_pool = fav_pool + other_pool[user_idx * 2 :] + other_pool[: user_idx * 2]

        # Primary reader gets an extra-rich shelf to showcase dashboard charts & progress bar
        if user["email"] == "reader@booksystem.local":
            completed_count, reading_count, want_count, wish_count = 10, 3, 5, 5
        else:
            completed_count = 4 + (user_idx % 5)
            reading_count = 2 + (user_idx % 2)
            want_count = 3 + (user_idx % 3)
            wish_count = 3 + (user_idx % 3)

        used_slugs: set[str] = set()
        cursor = 0

        def next_book() -> dict[str, Any]:
            nonlocal cursor
            while cursor < len(ordered_pool):
                cand = ordered_pool[cursor]
                cursor += 1
                if cand["slug"] not in used_slugs:
                    used_slugs.add(cand["slug"])
                    return cand
            raise RuntimeError("Insufficient books to populate reading list.")

        for c_idx in range(completed_count):
            book = next_book()
            reading_entries.append(
                {
                    "user_email": user["email"],
                    "book_slug": book["slug"],
                    "status": "COMPLETED",
                    "completed_month": 1 + ((c_idx + user_idx) % 11),
                    "completed_day": 4 + ((c_idx * 7 + user_idx * 3) % 24),
                }
            )
        for _ in range(reading_count):
            book = next_book()
            reading_entries.append(
                {
                    "user_email": user["email"],
                    "book_slug": book["slug"],
                    "status": "READING",
                    "completed_month": None,
                    "completed_day": None,
                }
            )
        for _ in range(want_count):
            book = next_book()
            reading_entries.append(
                {
                    "user_email": user["email"],
                    "book_slug": book["slug"],
                    "status": "WANT_TO_READ",
                    "completed_month": None,
                    "completed_day": None,
                }
            )
        for _ in range(wish_count):
            book = next_book()
            wishlists.append(
                {
                    "user_email": user["email"],
                    "book_slug": book["slug"],
                }
            )

    return reading_entries, wishlists


def _build_promotions() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build active storefront Offers and PUBLIC / UNLISTED / TARGETED Coupons."""
    offers = [
        {
            "title": "Software Engineering Builder Week",
            "badge_text": "10% OFF",
            "scope": Offer.Scope.GENRE,
            "genre_slug": "software-engineering",
            "book_slug": None,
            "target_segment": PromoTargetSegment.ALL_USERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.PERCENTAGE,
            "discount_value": "10.00",
            "valid_from_offset_days": -3,
            "valid_until_offset_days": 90,
            "is_active": True,
        },
        {
            "title": "Indian Literature Heritage Spotlight",
            "badge_text": "15% OFF",
            "scope": Offer.Scope.GENRE,
            "genre_slug": "indian-literature",
            "book_slug": None,
            "target_segment": PromoTargetSegment.ALL_USERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.PERCENTAGE,
            "discount_value": "15.00",
            "valid_from_offset_days": -2,
            "valid_until_offset_days": 75,
            "is_active": True,
        },
        {
            "title": "Exam Prep Season Saver",
            "badge_text": "₹75 OFF",
            "scope": Offer.Scope.GENRE,
            "genre_slug": "competitive-examinations",
            "book_slug": None,
            "target_segment": PromoTargetSegment.ALL_USERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.FIXED,
            "discount_value": "75.00",
            "valid_from_offset_days": -5,
            "valid_until_offset_days": 60,
            "is_active": True,
        },
        {
            "title": "Repeat Reader Pick: Designing Data-Intensive Applications",
            "badge_text": "12% VIP",
            "scope": Offer.Scope.BOOK,
            "genre_slug": None,
            "book_slug": "designing-data-intensive-applications",
            "target_segment": PromoTargetSegment.REPEAT_READERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.PERCENTAGE,
            "discount_value": "12.00",
            "valid_from_offset_days": -1,
            "valid_until_offset_days": 60,
            "is_active": True,
        },
        {
            "title": "Curated Design Studio Shelf",
            "badge_text": "10% OFF",
            "scope": Offer.Scope.GENRE,
            "genre_slug": "design-creativity",
            "book_slug": None,
            "target_segment": PromoTargetSegment.ALL_USERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.PERCENTAGE,
            "discount_value": "10.00",
            "valid_from_offset_days": -1,
            "valid_until_offset_days": 45,
            "is_active": True,
        },
    ]

    coupons = [
        {
            "code": "WELCOME15",
            "description": "15% off on orders above ₹499 (up to ₹200)",
            "visibility": Coupon.Visibility.PUBLIC,
            "target_segment": PromoTargetSegment.ALL_USERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.PERCENTAGE,
            "discount_value": "15.00",
            "min_order_amount": "499.00",
            "max_discount_amount": "200.00",
            "usage_limit": None,
            "per_user_limit": 2,
            "valid_from_offset_days": -10,
            "valid_until_offset_days": 120,
            "is_active": True,
        },
        {
            "code": "BOOKFEST100",
            "description": "Flat ₹100 off on curated book hauls above ₹899",
            "visibility": Coupon.Visibility.PUBLIC,
            "target_segment": PromoTargetSegment.ALL_USERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.FIXED,
            "discount_value": "100.00",
            "min_order_amount": "899.00",
            "max_discount_amount": None,
            "usage_limit": 200,
            "per_user_limit": 2,
            "valid_from_offset_days": -7,
            "valid_until_offset_days": 90,
            "is_active": True,
        },
        {
            "code": "NEWREADER10",
            "description": "10% welcome discount for first-time bookshop orders",
            "visibility": Coupon.Visibility.PUBLIC,
            "target_segment": PromoTargetSegment.NEW_CUSTOMERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.PERCENTAGE,
            "discount_value": "10.00",
            "min_order_amount": "299.00",
            "max_discount_amount": "150.00",
            "usage_limit": None,
            "per_user_limit": 1,
            "valid_from_offset_days": -15,
            "valid_until_offset_days": 120,
            "is_active": True,
        },
        {
            "code": "SECRET50",
            "description": "Unlisted ₹50 reward on orders above ₹299",
            "visibility": Coupon.Visibility.UNLISTED,
            "target_segment": PromoTargetSegment.ALL_USERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.FIXED,
            "discount_value": "50.00",
            "min_order_amount": "299.00",
            "max_discount_amount": None,
            "usage_limit": None,
            "per_user_limit": 1,
            "valid_from_offset_days": -10,
            "valid_until_offset_days": 120,
            "is_active": True,
        },
        {
            "code": "VIPREADER20",
            "description": "Exclusive 20% VIP reward for Aarav Kulkarni & invited readers",
            "visibility": Coupon.Visibility.TARGETED,
            "target_segment": PromoTargetSegment.SPECIFIC_USERS,
            "allowed_user_emails": [
                "reader@booksystem.local",
                "priya.sharma@example.in",
                "ananya.nair@example.in",
            ],
            "discount_type": PromoDiscountType.PERCENTAGE,
            "discount_value": "20.00",
            "min_order_amount": "499.00",
            "max_discount_amount": "250.00",
            "usage_limit": None,
            "per_user_limit": 2,
            "valid_from_offset_days": -5,
            "valid_until_offset_days": 90,
            "is_active": True,
        },
        {
            "code": "LOYALREADER12",
            "description": "12% Repeat Reader reward for active bookshop patrons",
            "visibility": Coupon.Visibility.TARGETED,
            "target_segment": PromoTargetSegment.REPEAT_READERS,
            "allowed_user_emails": [],
            "discount_type": PromoDiscountType.PERCENTAGE,
            "discount_value": "12.00",
            "min_order_amount": "599.00",
            "max_discount_amount": "180.00",
            "usage_limit": None,
            "per_user_limit": 2,
            "valid_from_offset_days": -5,
            "valid_until_offset_days": 90,
            "is_active": True,
        },
    ]
    return offers, coupons


def _compute_coupon_discount(coupon: dict[str, Any], subtotal: Decimal) -> Decimal:
    if subtotal < Decimal(coupon["min_order_amount"]):
        return Decimal("0.00")
    val = Decimal(coupon["discount_value"])
    if coupon["discount_type"] == PromoDiscountType.PERCENTAGE:
        discount = (subtotal * val / Decimal("100.00")).quantize(Decimal("0.01"))
    else:
        discount = val.quantize(Decimal("0.01"))
    if coupon["max_discount_amount"]:
        discount = min(discount, Decimal(coupon["max_discount_amount"]))
    return min(max(discount, Decimal("0.00")), subtotal)


def _build_orders(
    books: list[dict[str, Any]],
    users: list[dict[str, Any]],
    coupons: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generate 22 realistic historical and active orders across all statuses."""
    books_by_slug = {b["slug"]: b for b in books}
    coupons_by_code = {c["code"]: c for c in coupons}

    # Note: Keep siddharth.verma@example.in with 0 orders so NEW_CUSTOMERS promo eligibility works cleanly.
    order_specs: list[dict[str, Any]] = [
        # Primary reader (5 orders across every status)
        {
            "ref": "ORD-DEMO-001",
            "user_email": "reader@booksystem.local",
            "address_label": "Home",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": "WELCOME15",
            "days_ago": 58,
            "items": [("designing-data-intensive-applications", 1), ("clean-code", 1)],
        },
        {
            "ref": "ORD-DEMO-002",
            "user_email": "reader@booksystem.local",
            "address_label": "Office",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.CARD,
            "coupon_code": None,
            "days_ago": 41,
            "items": [("fluent-python", 1), ("malgudi-days", 1)],
        },
        {
            "ref": "ORD-DEMO-003",
            "user_email": "reader@booksystem.local",
            "address_label": "Home",
            "status": Order.Status.SHIPPED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": "VIPREADER20",
            "days_ago": 6,
            "items": [("cosmos", 1), ("a-brief-history-of-time", 1)],
        },
        {
            "ref": "ORD-DEMO-004",
            "user_email": "reader@booksystem.local",
            "address_label": "Parents Home",
            "status": Order.Status.PROCESSING,
            "payment_method": Order.PaymentMethod.COD,
            "coupon_code": None,
            "days_ago": 2,
            "items": [("the-guide", 1)],
        },
        {
            "ref": "ORD-DEMO-005",
            "user_email": "reader@booksystem.local",
            "address_label": "Home",
            "status": Order.Status.CANCELLED,
            "payment_method": Order.PaymentMethod.CARD,
            "coupon_code": None,
            "days_ago": 24,
            "items": [("refactoring-fowler", 1)],
        },
        # Priya Sharma (3 orders)
        {
            "ref": "ORD-DEMO-006",
            "user_email": "priya.sharma@example.in",
            "address_label": "Home",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": "WELCOME15",
            "days_ago": 47,
            "items": [("the-namesake", 1), ("india-after-gandhi", 1)],
        },
        {
            "ref": "ORD-DEMO-007",
            "user_email": "priya.sharma@example.in",
            "address_label": "Office",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.CARD,
            "coupon_code": "BOOKFEST100",
            "days_ago": 19,
            "items": [("the-anarchy", 1), ("murder-on-the-orient-express", 1)],
        },
        {
            "ref": "ORD-DEMO-008",
            "user_email": "priya.sharma@example.in",
            "address_label": "Home",
            "status": Order.Status.PLACED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": None,
            "days_ago": 1,
            "items": [("the-ministry-of-utmost-happiness", 1)],
        },
        # Rohan Iyer (2 orders)
        {
            "ref": "ORD-DEMO-009",
            "user_email": "rohan.iyer@example.in",
            "address_label": "Home",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": None,
            "days_ago": 35,
            "items": [("the-design-of-everyday-things", 1), ("steal-like-an-artist", 1)],
        },
        {
            "ref": "ORD-DEMO-010",
            "user_email": "rohan.iyer@example.in",
            "address_label": "Home",
            "status": Order.Status.SHIPPED,
            "payment_method": Order.PaymentMethod.CARD,
            "coupon_code": "SECRET50",
            "days_ago": 4,
            "items": [("clean-architecture", 1), ("dont-make-me-think", 1)],
        },
        # Ananya Nair (3 orders)
        {
            "ref": "ORD-DEMO-011",
            "user_email": "ananya.nair@example.in",
            "address_label": "Home",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.CARD,
            "coupon_code": "WELCOME15",
            "days_ago": 51,
            "items": [("the-emperor-of-all-maladies", 1), ("meditations-marcus-aurelius", 1)],
        },
        {
            "ref": "ORD-DEMO-012",
            "user_email": "ananya.nair@example.in",
            "address_label": "Hostel",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": "LOYALREADER12",
            "days_ago": 16,
            "items": [("the-gene-an-intimate-history", 1), ("letters-from-a-stoic", 1)],
        },
        {
            "ref": "ORD-DEMO-013",
            "user_email": "ananya.nair@example.in",
            "address_label": "Hostel",
            "status": Order.Status.PLACED,
            "payment_method": Order.PaymentMethod.COD,
            "coupon_code": None,
            "days_ago": 0,
            "items": [("pale-blue-dot", 1)],
        },
        # Vikram Deshmukh (2 orders)
        {
            "ref": "ORD-DEMO-014",
            "user_email": "vikram.deshmukh@example.in",
            "address_label": "Hostel",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.COD,
            "coupon_code": "BOOKFEST100",
            "days_ago": 39,
            "items": [
                ("indian-polity-for-civil-services", 1),
                ("quantitative-aptitude-for-competitive-examinations", 1),
            ],
        },
        {
            "ref": "ORD-DEMO-015",
            "user_email": "vikram.deshmukh@example.in",
            "address_label": "Hostel",
            "status": Order.Status.PROCESSING,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": None,
            "days_ago": 3,
            "items": [("indian-art-and-culture", 1)],
        },
        # Meera Joshi (2 orders)
        {
            "ref": "ORD-DEMO-016",
            "user_email": "meera.joshi@example.in",
            "address_label": "Home",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": "WELCOME15",
            "days_ago": 31,
            "items": [("governance-in-india", 1), ("objective-indian-polity", 1)],
        },
        {
            "ref": "ORD-DEMO-017",
            "user_email": "meera.joshi@example.in",
            "address_label": "Office",
            "status": Order.Status.SHIPPED,
            "payment_method": Order.PaymentMethod.CARD,
            "coupon_code": None,
            "days_ago": 5,
            "items": [("indian-economy-for-civil-services", 1), ("mans-search-for-meaning", 1)],
        },
        # Kabir Mehta (2 orders)
        {
            "ref": "ORD-DEMO-018",
            "user_email": "kabir.mehta@example.in",
            "address_label": "Home",
            "status": Order.Status.DELIVERED,
            "payment_method": Order.PaymentMethod.CARD,
            "coupon_code": "BOOKFEST100",
            "days_ago": 27,
            "items": [("thinking-fast-and-slow", 1), ("the-psychology-of-money", 1), ("atomic-habits", 1)],
        },
        {
            "ref": "ORD-DEMO-019",
            "user_email": "kabir.mehta@example.in",
            "address_label": "Home",
            "status": Order.Status.CANCELLED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": None,
            "days_ago": 14,
            "items": [("fault-lines", 1)],
        },
        # Divya Krishnan (2 orders)
        {
            "ref": "ORD-DEMO-020",
            "user_email": "divya.krishnan@example.in",
            "address_label": "Home",
            "status": Order.Status.SHIPPED,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": "WELCOME15",
            "days_ago": 7,
            "items": [("and-then-there-were-none", 1), ("emotional-design", 1)],
        },
        {
            "ref": "ORD-DEMO-021",
            "user_email": "divya.krishnan@example.in",
            "address_label": "Home",
            "status": Order.Status.PLACED,
            "payment_method": Order.PaymentMethod.CARD,
            "coupon_code": None,
            "days_ago": 1,
            "items": [("the-girl-with-the-dragon-tattoo", 1)],
        },
        # Tanvi Bhat (1 order)
        {
            "ref": "ORD-DEMO-022",
            "user_email": "tanvi.bhat@example.in",
            "address_label": "Home",
            "status": Order.Status.PROCESSING,
            "payment_method": Order.PaymentMethod.UPI,
            "coupon_code": "SECRET50",
            "days_ago": 2,
            "items": [("stillness-is-the-key", 1), ("swami-and-friends", 1)],
        },
    ]

    users_by_email = {u["email"]: u for u in users}
    built_orders: list[dict[str, Any]] = []

    for idx, spec in enumerate(order_specs, start=1):
        user = users_by_email[spec["user_email"]]
        addr = next(
            (a for a in user["addresses"] if a["label"] == spec["address_label"]),
            user["addresses"][0],
        )
        header = f"{addr['recipient_name']} ({addr['label']})"
        shipping_address = (
            f"{header}\n"
            f"{addr['address_line']}\n"
            f"{addr['city']}, {addr['state']} - {addr['pincode']}\n"
            f"Phone: {addr['phone_number']}"
        )

        items_payload: list[dict[str, Any]] = []
        subtotal = Decimal("0.00")
        for slug, qty in spec["items"]:
            book = books_by_slug[slug]
            unit_price = Decimal(book["price"])
            line_total = (unit_price * qty).quantize(Decimal("0.01"))
            subtotal += line_total
            items_payload.append(
                {
                    "book_slug": slug,
                    "quantity": qty,
                    "unit_price": f"{unit_price:.2f}",
                    "sub_total": f"{line_total:.2f}",
                }
            )

        coupon_code = spec["coupon_code"]
        discount = Decimal("0.00")
        if coupon_code:
            discount = _compute_coupon_discount(coupons_by_code[coupon_code], subtotal)

        net_total = max(Decimal("0.00"), subtotal - discount)
        delivery_fee = (
            Decimal("0.00") if net_total >= FREE_DELIVERY_THRESHOLD else STANDARD_DELIVERY_FEE
        )
        total_amount = (net_total + delivery_fee).quantize(Decimal("0.01"))

        status = spec["status"]
        method = spec["payment_method"]
        tx_token = f"TXN-DEMO{idx:04d}A{idx % 9}"
        if status == Order.Status.CANCELLED:
            payment_status = "FAILED"
            transaction_id = f"{tx_token} (Refunded)" if method != Order.PaymentMethod.COD else "CANCELLED"
            paid = False
        elif method in {Order.PaymentMethod.UPI, Order.PaymentMethod.CARD}:
            payment_status = "COMPLETED"
            transaction_id = tx_token
            paid = True
        elif status == Order.Status.DELIVERED:
            payment_status = "COMPLETED"
            transaction_id = f"COD-DEMO{idx:04d}"
            paid = True
        else:
            payment_status = "PENDING"
            transaction_id = ""
            paid = False

        built_orders.append(
            {
                "ref": spec["ref"],
                "user_email": spec["user_email"],
                "days_ago": spec["days_ago"],
                "subtotal_amount": f"{subtotal:.2f}",
                "discount_amount": f"{discount:.2f}",
                "delivery_fee": f"{delivery_fee:.2f}",
                "total_amount": f"{total_amount:.2f}",
                "coupon_code": coupon_code,
                "status": status,
                "payment_method": method,
                "shipping_address": shipping_address,
                "items": items_payload,
                "payment": {
                    "transaction_id": transaction_id,
                    "amount": f"{total_amount:.2f}",
                    "status": payment_status,
                    "paid": paid,
                },
            }
        )

    return built_orders


def _build_notifications(
    books: list[dict[str, Any]],
    orders: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build realistic order and stock alert notifications for customers and admins."""
    notifications: list[dict[str, Any]] = []

    # Customer notifications for primary reader orders
    for order in orders:
        if order["user_email"] != "reader@booksystem.local":
            continue
        notifications.append(
            {
                "user_email": order["user_email"],
                "title": f"Order {order['ref']} · {order['status'].title()}",
                "message": (
                    f"Your order totaling ₹{order['total_amount']} is currently "
                    f"{order['status'].lower()}."
                ),
                "link_type": "order",
                "link_ref": order["ref"],
                "category": "ORDER",
                "is_read": order["status"] in {Order.Status.DELIVERED, Order.Status.CANCELLED},
                "days_ago": order["days_ago"],
            }
        )

    # Admin low-stock & out-of-stock notifications
    for idx, book in enumerate(books):
        if book["stock"] == 0:
            notifications.append(
                {
                    "user_email": "admin@booksystem.local",
                    "title": f"Out of stock: {book['title']}"[:120],
                    "message": f'"{book["title"]}" has reached 0 copies and needs restocking.'[:280],
                    "link_type": "book_edit",
                    "link_ref": book["slug"],
                    "category": "STOCK",
                    "is_read": False,
                    "days_ago": 1 + idx % 3,
                }
            )
        elif book["stock"] <= 4:
            notifications.append(
                {
                    "user_email": "admin@booksystem.local",
                    "title": f"Low stock alert: {book['title']}"[:120],
                    "message": f'Only {book["stock"]} copies left of "{book["title"]}".'[:280],
                    "link_type": "book_edit",
                    "link_ref": book["slug"],
                    "category": "STOCK",
                    "is_read": idx % 2 == 0,
                    "days_ago": 2 + idx % 5,
                }
            )

    # Admin recent order alerts
    for order in orders[:4]:
        notifications.append(
            {
                "user_email": "admin@booksystem.local",
                "title": f"Order {order['ref']} ({order['status'].title()})",
                "message": f"{order['user_email']} placed {order['ref']} for ₹{order['total_amount']}.",
                "link_type": "manage_orders",
                "link_ref": "",
                "category": "ORDER",
                "is_read": order["days_ago"] > 10,
                "days_ago": order["days_ago"],
            }
        )

    return notifications


def _validate_users(users: list[dict[str, Any]], genre_slugs: set[str]) -> None:
    """Validate all user and address payloads against apps.core.validators SSOT."""
    seen_emails: set[str] = set()
    seen_usernames: set[str] = set()
    for user in users:
        email = user["email"].strip().lower()
        if email in seen_emails:
            raise ValueError(f"Duplicate email in demo users: {email}")
        seen_emails.add(email)

        username = validate_username(user["username"])
        if username in seen_usernames:
            raise ValueError(f"Duplicate username in demo users: {username}")
        seen_usernames.add(username)

        validate_person_name(user["first_name"])
        validate_person_name(user["last_name"])
        goal = validate_reading_goal(user["annual_reading_goal"])
        if not (12 <= goal <= 50):
            raise ValueError(f"Goal out of 12..50 range for {email}: {goal}")
        for g_slug in user["favorite_genres"]:
            if g_slug not in genre_slugs:
                raise ValueError(f"Unknown favorite genre {g_slug} for {email}")

        for addr in user["addresses"]:
            validate_person_name(addr["recipient_name"])
            validate_indian_mobile(addr["phone_number"])
            validate_address_line(addr["address_line"])
            validate_city(addr["city"])
            validate_state(addr["state"])
            validate_indian_pincode(addr["pincode"])


class Command(BaseCommand):
    """Fetch real Open Library metadata and generate reproducible demo_data/*.json files."""

    help = "Fetch Open Library book metadata and write formatted demo_data/*.json fixtures."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--output-dir",
            default=str(Path(settings.BASE_DIR) / "demo_data"),
            help="Target directory for generated JSON fixtures (default: <BASE_DIR>/demo_data).",
        )
        parser.add_argument(
            "--covers-dir",
            default=str(Path(settings.BASE_DIR) / "static" / "images" / "covers"),
            help="Target directory for saved local cover images (default: <BASE_DIR>/static/images/covers).",
        )
        parser.add_argument(
            "--skip-network",
            action="store_true",
            help="Skip live Open Library requests and build fixtures using local enrichment only.",
        )
        parser.add_argument(
            "--timeout",
            type=int,
            default=8,
            help="HTTP timeout in seconds for Open Library requests (default: 8).",
        )

    def handle(self, *args, **options) -> None:
        output_dir = Path(options["output_dir"])
        output_dir.mkdir(parents=True, exist_ok=True)
        covers_dir = Path(options["covers_dir"])
        skip_network: bool = bool(options["skip_network"])
        timeout: int = max(2, int(options["timeout"]))

        genres_by_slug = {g["slug"]: g for g in GENRES_CATALOG}
        author_names = {a["name"] for a in AUTHORS_CATALOG}
        if len(author_names) != len(AUTHORS_CATALOG):
            raise ValueError("Duplicate author names in AUTHORS_CATALOG.")

        # Validate every book author/genre reference upfront
        for spec in BOOKS_CATALOG:
            if spec["author"] not in author_names:
                raise ValueError(f"Unknown author {spec['author']} for {spec['title']}")
            if spec["genre"] not in genres_by_slug:
                raise ValueError(f"Unknown genre {spec['genre']} for {spec['title']}")

        _validate_users(DEMO_USERS, set(genres_by_slug))

        ol_batch: dict[str, dict[str, Any]] = {}
        if not skip_network:
            self.stdout.write("Fetching book metadata and cover images from Open Library API...")
            ol_batch = _fetch_openlibrary_batch(
                [b["isbn"] for b in BOOKS_CATALOG],
                timeout=timeout,
            )

        books: list[dict[str, Any]] = []
        if skip_network:
            books = [
                _enrich_book_record(
                    spec,
                    ol_batch,
                    genres_by_slug,
                    covers_dir=covers_dir,
                    skip_network=True,
                    timeout=timeout,
                )
                for spec in BOOKS_CATALOG
            ]
        else:
            with ThreadPoolExecutor(max_workers=12) as pool:
                books = list(
                    pool.map(
                        lambda spec: _enrich_book_record(
                            spec,
                            ol_batch,
                            genres_by_slug,
                            covers_dir=covers_dir,
                            skip_network=False,
                            timeout=timeout,
                        ),
                        BOOKS_CATALOG,
                    )
                )

        local_cover_count = sum(
            1 for b in books if b["cover_url"].startswith("/static/images/covers/")
        )
        svg_fallback_count = len(books) - local_cover_count

        reviews = _build_reviews(books, DEMO_USERS)
        reading_lists, wishlists = _build_reading_and_wishlists(books, DEMO_USERS)
        offers, coupons = _build_promotions()
        orders = _build_orders(books, DEMO_USERS, coupons)
        notifications = _build_notifications(books, orders)

        activity_payload = {
            "users": DEMO_USERS,
            "reviews": reviews,
            "reading_lists": reading_lists,
            "wishlists": wishlists,
            "offers": offers,
            "coupons": coupons,
            "orders": orders,
            "notifications": notifications,
        }

        files_to_write = {
            "genres.json": GENRES_CATALOG,
            "authors.json": AUTHORS_CATALOG,
            "books.json": books,
            "users_and_activity.json": activity_payload,
        }
        for filename, payload in files_to_write.items():
            target = output_dir / filename
            target.write_text(
                json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Built demo_data in {output_dir}: "
                f"{len(GENRES_CATALOG)} genres, {len(AUTHORS_CATALOG)} authors, "
                f"{len(books)} books ({local_cover_count} saved local covers, "
                f"{svg_fallback_count} SVG fallbacks), {len(DEMO_USERS)} users, "
                f"{len(reviews)} reviews, {len(reading_lists)} reading entries, "
                f"{len(wishlists)} wishlists, {len(orders)} orders, "
                f"{len(offers)} offers, {len(coupons)} coupons."
            )
        )
