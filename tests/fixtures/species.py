"""Realistic (trimmed) API responses for species from different continents."""

GBIF_MATCH = {
    "Bellis perennis": {  # Europe
        "usageKey": 3117424,
        "scientificName": "Bellis perennis L.",
        "canonicalName": "Bellis perennis",
        "rank": "SPECIES",
        "status": "ACCEPTED",
        "confidence": 99,
        "matchType": "EXACT",
        "kingdom": "Plantae",
        "phylum": "Tracheophyta",
        "class": "Magnoliopsida",
        "order": "Asterales",
        "family": "Asteraceae",
        "genus": "Bellis",
        "species": "Bellis perennis",
        "speciesKey": 3117424,
        "genusKey": 3117399,
    },
    "Bellis hortensis": {  # synonym
        "usageKey": 3117425,
        "acceptedUsageKey": 3117424,
        "scientificName": "Bellis hortensis Mill.",
        "canonicalName": "Bellis hortensis",
        "rank": "SPECIES",
        "status": "SYNONYM",
        "confidence": 98,
        "matchType": "EXACT",
        "kingdom": "Plantae",
        "phylum": "Tracheophyta",
        "class": "Magnoliopsida",
        "order": "Asterales",
        "family": "Asteraceae",
        "genus": "Bellis",
        "species": "Bellis perennis",
    },
    "Leucanthemum vulgare": {
        "usageKey": 3117395,
        "scientificName": "Leucanthemum vulgare Lam.",
        "canonicalName": "Leucanthemum vulgare",
        "rank": "SPECIES",
        "status": "ACCEPTED",
        "confidence": 98,
        "matchType": "EXACT",
        "kingdom": "Plantae",
        "phylum": "Tracheophyta",
        "class": "Magnoliopsida",
        "order": "Asterales",
        "family": "Asteraceae",
        "genus": "Leucanthemum",
        "species": "Leucanthemum vulgare",
    },
    "Jacaranda mimosifolia": {  # South America
        "usageKey": 3172604,
        "scientificName": "Jacaranda mimosifolia D.Don",
        "canonicalName": "Jacaranda mimosifolia",
        "rank": "SPECIES",
        "status": "ACCEPTED",
        "confidence": 99,
        "matchType": "EXACT",
        "kingdom": "Plantae",
        "phylum": "Tracheophyta",
        "class": "Magnoliopsida",
        "order": "Lamiales",
        "family": "Bignoniaceae",
        "genus": "Jacaranda",
        "species": "Jacaranda mimosifolia",
    },
    "Eucalyptus globulus": {  # Australia
        "usageKey": 3176236,
        "scientificName": "Eucalyptus globulus Labill.",
        "canonicalName": "Eucalyptus globulus",
        "rank": "SPECIES",
        "status": "ACCEPTED",
        "confidence": 99,
        "matchType": "EXACT",
        "kingdom": "Plantae",
        "phylum": "Tracheophyta",
        "class": "Magnoliopsida",
        "order": "Myrtales",
        "family": "Myrtaceae",
        "genus": "Eucalyptus",
        "species": "Eucalyptus globulus",
    },
    "Protea cynaroides": {  # Africa
        "usageKey": 5615398,
        "scientificName": "Protea cynaroides (L.) L.",
        "canonicalName": "Protea cynaroides",
        "rank": "SPECIES",
        "status": "ACCEPTED",
        "confidence": 99,
        "matchType": "EXACT",
        "kingdom": "Plantae",
        "phylum": "Tracheophyta",
        "class": "Magnoliopsida",
        "order": "Proteales",
        "family": "Proteaceae",
        "genus": "Protea",
        "species": "Protea cynaroides",
    },
    "Acer palmatum": {  # Asia
        "usageKey": 3189846,
        "scientificName": "Acer palmatum Thunb.",
        "canonicalName": "Acer palmatum",
        "rank": "SPECIES",
        "status": "ACCEPTED",
        "confidence": 99,
        "matchType": "EXACT",
        "kingdom": "Plantae",
        "phylum": "Tracheophyta",
        "class": "Magnoliopsida",
        "order": "Sapindales",
        "family": "Sapindaceae",
        "genus": "Acer",
        "species": "Acer palmatum",
    },
    "Belis perenis": {  # misspelling -> fuzzy
        "usageKey": 3117424,
        "scientificName": "Bellis perennis L.",
        "canonicalName": "Bellis perennis",
        "rank": "SPECIES",
        "status": "ACCEPTED",
        "confidence": 88,
        "matchType": "FUZZY",
        "kingdom": "Plantae",
        "family": "Asteraceae",
        "genus": "Bellis",
        "species": "Bellis perennis",
    },
}
GBIF_NO_MATCH = {"confidence": 100, "matchType": "NONE", "synonym": False, "note": "No match because of too little confidence"}

GBIF_SPECIES = {
    3117424: {
        "key": 3117424,
        "scientificName": "Bellis perennis L.",
        "canonicalName": "Bellis perennis",
        "authorship": "L.",
        "kingdom": "Plantae",
        "phylum": "Tracheophyta",
        "class": "Magnoliopsida",
        "order": "Asterales",
        "family": "Asteraceae",
        "genus": "Bellis",
        "species": "Bellis perennis",
        "genusKey": 3117399,
        "taxonomicStatus": "ACCEPTED",
        "rank": "SPECIES",
    },
}

PLANTNET_RESPONSE = {
    "query": {"project": "all", "organs": ["flower"]},
    "language": "de",
    "preferedReferential": "k-world-flora",
    "bestMatch": "Bellis perennis L.",
    "results": [
        {
            "score": 0.71,
            "species": {
                "scientificNameWithoutAuthor": "Bellis perennis",
                "scientificNameAuthorship": "L.",
                "genus": {"scientificNameWithoutAuthor": "Bellis"},
                "family": {"scientificNameWithoutAuthor": "Asteraceae"},
                "commonNames": ["Gänseblümchen", "Maßliebchen"],
            },
            "gbif": {"id": "3117424"},
            "powo": {"id": "urn:lsid:ipni.org:names:178413-1"},
        },
        {
            "score": 0.12,
            "species": {
                "scientificNameWithoutAuthor": "Leucanthemum vulgare",
                "scientificNameAuthorship": "Lam.",
                "genus": {"scientificNameWithoutAuthor": "Leucanthemum"},
                "family": {"scientificNameWithoutAuthor": "Asteraceae"},
                "commonNames": ["Wiesen-Margerite"],
            },
            "gbif": {"id": "3117395"},
        },
    ],
    "remainingIdentificationRequests": 487,
    "version": "2025-01-17 (7.3)",
}

PLANTID_RESPONSE = {
    "access_token": "abc",
    "status": "COMPLETED",
    "result": {
        "is_plant": {"probability": 0.99, "binary": True},
        "classification": {
            "suggestions": [
                {
                    "id": "1",
                    "name": "Bellis hortensis",
                    "probability": 0.88,  # provider uses a synonym
                    "details": {
                        "common_names": ["Gänseblümchen"],
                        "taxonomy": {"family": "Asteraceae", "genus": "Bellis"},
                        "url": "https://en.wikipedia.org/wiki/Bellis_perennis",
                        "gbif_id": 3117424,
                    },
                },
                {
                    "id": "2",
                    "name": "Leucanthemum vulgare",
                    "probability": 0.05,
                    "details": {"common_names": ["oxeye daisy"], "taxonomy": {"family": "Asteraceae"}},
                },
            ]
        },
    },
}

WFO_MATCH = {
    "inputString": "Bellis perennis",
    "match": {
        "wfo_id": "wfo-0000072578",
        "full_name_plain": "Bellis perennis L.",
        "placement": "Code/Plantae/Angiosperms/Asterales/Asteraceae/Bellis/perennis",
    },
    "candidates": [],
}
WFO_TAXON = {
    "data": {
        "taxonNameById": {
            "id": "wfo-0000072578",
            "fullNameStringPlain": "Bellis perennis L.",
            "role": "accepted",
            "currentPreferredUsage": {
                "id": "wfo-0000072578-2026-06",
                "hasName": {"id": "wfo-0000072578", "fullNameStringPlain": "Bellis perennis L."},
                "hasSynonym": [{"id": "wfo-0000016063", "fullNameStringPlain": "Bellis hortensis Mill."}],
            },
        }
    }
}

INAT_TAXA = {
    "total_results": 1,
    "results": [
        {
            "id": 55563,
            "name": "Bellis perennis",
            "rank": "species",
            "preferred_common_name": "Gänseblümchen",
            "observations_count": 162460,
            "wikipedia_url": "http://en.wikipedia.org/wiki/Bellis_perennis",
        }
    ],
}
INAT_HISTOGRAM = {
    "total_results": 12,
    "results": {
        "month_of_year": {
            "1": 419,
            "2": 622,
            "3": 1494,
            "4": 4020,
            "5": 3905,
            "6": 4582,
            "7": 2850,
            "8": 1537,
            "9": 1510,
            "10": 1090,
            "11": 722,
            "12": 340,
        }
    },
}
INAT_SIMILAR = {
    "total_results": 2,
    "results": [
        {"count": 185, "taxon": {"id": 53178, "name": "Leucanthemum vulgare", "preferred_common_name": "oxeye daisy"}},
        {"count": 138, "taxon": {"id": 82860, "name": "Bellis sylvestris", "preferred_common_name": "southern daisy"}},
    ],
}
INAT_SPECIES_COUNTS = {
    "total_results": 2,
    "results": [
        {
            "count": 8,
            "taxon": {"id": 55563, "name": "Bellis perennis", "rank": "species", "preferred_common_name": "Gänseblümchen"},
        },
        {
            "count": 5,
            "taxon": {
                "id": 53178,
                "name": "Leucanthemum vulgare",
                "rank": "species",
                "preferred_common_name": "Wiesen-Margerite",
            },
        },
    ],
}

WIKI_DE = {
    "batchcomplete": True,
    "query": {
        "redirects": [{"from": "Bellis perennis", "to": "Gänseblümchen"}],
        "pages": [
            {
                "pageid": 1,
                "title": "Gänseblümchen",
                "fullurl": "https://de.wikipedia.org/wiki/G%C3%A4nsebl%C3%BCmchen",
                "pageprops": {"wikibase_item": "Q131126"},
                "touched": "2026-10-01T00:00:00Z",
                "extract": "Das Gänseblümchen (Bellis perennis) ist eine Pflanzenart aus der Familie der Korbblütler.\n\n"
                "== Beschreibung ==\nDie Laubblätter stehen in einer grundständigen Rosette. "
                "Die Blütenkörbchen sind einzeln. Die Früchte sind Achänen.\n\n"
                "== Namensherkunft ==\nDer Gattungsname Bellis leitet sich vom lateinischen bellus (hübsch) ab.\n\n"
                "== Nutzung ==\nJunge Blätter und Blüten werden als Salat gegessen.\n\n"
                "== Kulturgeschichte ==\nIn der germanischen Mythologie war es der Göttin Freya geweiht.\n\n"
                "== Einzelnachweise ==\n1. Quelle",
            }
        ],
    },
}
WIKI_EN = {
    "batchcomplete": True,
    "query": {
        "pages": [
            {
                "pageid": 2,
                "title": "Bellis perennis",
                "fullurl": "https://en.wikipedia.org/wiki/Bellis_perennis",
                "extract": "Bellis perennis, the daisy, is a European species of the family Asteraceae.\n\n"
                "== Etymology ==\nThe name daisy derives from Old English dæges ēage, day's eye.\n\n"
                "== Uses ==\nThe leaves are edible.\n\n== References ==\nx",
            }
        ]
    },
}

POWO_SEARCH = {
    "totalResults": 1,
    "results": [
        {
            "accepted": True,
            "author": "L.",
            "family": "Asteraceae",
            "name": "Bellis perennis",
            "rank": "Species",
            "fqId": "urn:lsid:ipni.org:names:178413-1",
        }
    ],
}
POWO_TAXON = {
    "name": "Bellis perennis",
    "authors": "L.",
    "taxonomicStatus": "Accepted",
    "synonyms": [{"name": "Bellis hortensis", "author": "Mill.", "fqId": "urn:lsid:ipni.org:names:1"}],
    "distribution": {
        "natives": [
            {"name": "Germany", "tdwgCode": "GER", "establishment": "Native"},
            {"name": "France", "tdwgCode": "FRA", "establishment": "Native"},
        ],
        "introduced": [{"name": "New Zealand North", "tdwgCode": "NZN", "establishment": "Introduced"}],
    },
}
