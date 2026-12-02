"""Knowledge for the fruit-photo classes of the multi-fruit EfficientNet model (see app.vision.disease.FRUIT_MULTI).

Same field order as app.knowledge.diseases.DiseaseInfo. Classes the knowledge base already covers (apple scab,
guava/mango/pomegranate anthracnose, pomegranate alternaria/bacterial blight/cercospora) reuse those entries via
FRUIT_LABELS; this module adds only the new ones. Compiled from general extension references; not reviewed by a
local agronomist, and no product doses are given.
"""

# ruff: noqa: E501  (prose reads better unwrapped)
from typing import Any

_FUNGICIDE = "If pressure is high: a fungicide registered locally for this disease, applied exactly per the label and rotated between modes of action."
_PICK = "Pick off and destroy rotting or damaged fruit, including fruit on the ground; do not compost it."
_HANDLE = "Harvest and handle fruit gently; wounds and bruises let rot fungi in."
_COOL = "Cool fruit soon after harvest and store it clean, dry and well ventilated."

FRUIT_MORE: tuple[tuple[Any, ...], ...] = (
    (
        "apple_marssonina_blotch",
        "Apple Marssonina blotch",
        "Diplocarpon coronariae (Marssonina coronaria)",
        "fungus",
        ("apple",),
        "A fungal leaf-and-fruit disease that causes early leaf fall and dark blotches on fruit, common in humid apple areas such as Himachal Pradesh and Kashmir.",
        (
            "Dark brown to black blotches on the leaf surface that join up, with leaves yellowing and falling early",
            "Small dark, slightly sunken spots or blotches on the fruit skin",
        ),
        "The fungus survives the winter in fallen infected leaves.",
        "Warm, rainy weather from mid to late summer.",
        "Spores are splashed by rain from fallen leaves into the canopy and onto fruit.",
        ("Rake up and destroy fallen leaves", "Prune out heavily infected shoots", _FUNGICIDE),
        (
            "Prune for an open canopy that dries quickly after rain",
            "Remove leaf litter under the trees before spring",
            "Follow the regional spray calendar from the horticulture department during the rainy season",
        ),
        ("Leaf-litter removal and open canopies reduce the number of sprays needed",),
        ("Leaves on the lower canopy after rain", "Fruit surface in mid and late summer"),
        "If leaves are falling early across the orchard, as next year's crop suffers too.",
    ),
    (
        "apple_fruit_rot",
        "Apple fruit rot (black rot / bitter rot)",
        "Botryosphaeria obtusa (black rot) or Colletotrichum spp. (bitter rot)",
        "fungus",
        ("apple",),
        "Fungal rots of the apple fruit. The model's class groups black rot and bitter rot together, so the exact fungus is not known from the photo.",
        (
            "A brown spot on the fruit that grows into a firm rot, often with rings",
            "Black rot: rot turning dark brown to black, fruit later shrivels into a mummy",
            "Bitter rot: sunken round spots, sometimes with pink or orange spore masses in rings",
        ),
        "The fungi survive in mummified fruit, dead wood and cankers in the tree.",
        "Warm, wet weather during fruit development; wounds from insects, hail or handling.",
        "Spores are splashed by rain from mummies and cankers onto fruit.",
        (_PICK, "Remove mummified fruit and dead or cankered wood from the tree", _FUNGICIDE),
        (
            "Prune out dead wood and cankers in winter",
            "Control fruit-feeding insects that wound the skin",
            _HANDLE,
            _COOL,
        ),
        ("Orchard sanitation (mummies, dead wood) is the main control and reduces spraying",),
        ("Fruit from mid-season onwards, especially after warm rain", "Mummies left in the tree"),
        "If many fruit are rotting on the tree, to confirm which fungus it is.",
    ),
    (
        "guava_fruit_fly",
        "Fruit fly damage on guava (a pest)",
        "Fruit flies (Bactrocera spp., e.g. B. dorsalis and B. correcta)",
        "insect",
        ("guava",),
        "Fruit flies lay eggs under the skin of ripening guavas; the maggots feed inside and the fruit rots and drops.",
        (
            "Small puncture marks on the fruit skin, sometimes oozing",
            "Soft, discoloured or rotting patches around the punctures",
            "Maggots inside the fruit; early fruit drop",
        ),
        "Female flies lay eggs in ripening fruit; larvae drop to the soil to pupate.",
        "Warm, humid weather and a continuous supply of ripening fruit (especially the rainy-season crop).",
        "Adult flies move between orchards and host fruits; infested fruit left on the ground breeds the next generation.",
        (
            "Collect and destroy fallen and infested fruit every few days (bury deeply or seal in bags)",
            "Use methyl eugenol or bait traps to monitor and reduce male flies",
            "Ask an extension officer about a locally registered bait spray if damage is high",
        ),
        (
            "Harvest fruit at mature-green stage, before it turns fully ripe on the tree",
            "Bag individual fruit where practical",
            "Plough or hoe under the trees to expose pupae in the soil",
            "Coordinate trapping with neighbouring orchards",
        ),
        (
            "Traps, fruit bagging and orchard hygiene before any insecticide",
            "Protect natural enemies such as parasitic wasps",
        ),
        ("Trap catches every week during fruiting", "Fallen fruit for maggots"),
        "If more than a few percent of fruit show punctures, as losses rise quickly.",
    ),
    (
        "mango_alternaria",
        "Mango Alternaria black spot / fruit rot",
        "Alternaria alternata",
        "fungus",
        ("mango",),
        "A fungal disease that causes black spots on the fruit skin, mostly showing up after harvest during ripening and storage.",
        (
            "Small dark brown to black spots on the fruit skin, often near the stem end",
            "Spots enlarge and join during ripening; flesh beneath may rot",
        ),
        "The fungus infects fruit in the orchard and stays quiet until ripening.",
        "Humid weather before harvest; long or warm storage.",
        "Airborne spores from leaves, twigs and plant debris.",
        (_PICK, "Discard spotted fruit before packing", _FUNGICIDE),
        (
            _HANDLE,
            "Hot-water treatment of fruit after harvest, as advised by an extension officer",
            _COOL,
            "Keep the orchard floor and canopy free of dead plant material",
        ),
        ("Good post-harvest handling reduces losses without extra orchard sprays",),
        ("Fruit during ripening and storage", "Pre-harvest weather"),
        "If many stored fruit spot or rot within a few days.",
    ),
    (
        "mango_black_mould_rot",
        "Mango black mould rot",
        "Aspergillus niger",
        "fungus",
        ("mango",),
        "A post-harvest rot in which a black, powdery mould grows on wounded or over-ripe mango fruit.",
        (
            "Soft rot that starts at a wound or the stem end",
            "Black, sooty powder (spores) on the rotting area",
        ),
        "A common mould in soil and air that enters fruit through wounds.",
        "Warm storage, bruising, sap burn and over-ripening.",
        "Spores in the air and on dirty crates and packing areas.",
        (_PICK, "Separate and destroy mouldy fruit straight away so spores do not spread"),
        (
            _HANDLE,
            "Desap fruit (stem down) so latex does not burn the skin",
            "Clean crates and packing areas regularly",
            _COOL,
        ),
        ("Hygiene and careful handling are enough in most cases; no orchard sprays are aimed at this mould",),
        ("Fruit in storage and transport", "Wounds and sap-burn marks"),
        "If rot appears in many boxes, to check storage temperature and handling.",
    ),
    (
        "mango_stem_end_rot",
        "Mango stem-end rot",
        "Lasiodiplodia theobromae (and related fungi)",
        "fungus",
        ("mango",),
        "A post-harvest rot that starts at the stalk end of the fruit and spreads quickly as the fruit ripens.",
        (
            "Dark brown to black, water-soaked rot spreading from the stem end",
            "Rot moves fast in ripe fruit; flesh turns soft and dark",
        ),
        "The fungus lives in twigs and dead branches (it also causes mango die-back) and enters the fruit stalk.",
        "Hot, humid weather; long storage; damaged or very short fruit stalks.",
        "Spores from dead twigs in the canopy reach the stalk end before or during harvest.",
        (_PICK, "Prune out dead and dying twigs in the canopy", _FUNGICIDE),
        (
            "Harvest with a short piece of stalk (about 1 cm) attached",
            "Hot-water treatment after harvest, as advised by an extension officer",
            _COOL,
        ),
        ("Canopy sanitation reduces both die-back and stem-end rot",),
        ("Stem end of fruit during ripening", "Dead twigs in the canopy"),
        "If fruit rots from the stem end within days of harvest.",
    ),
)

# (crop, disease label used by the fruit model) -> knowledge key.
FRUIT_LABELS: dict[tuple[str, str], str] = {
    ("apple", "Marssonina blotch"): "apple_marssonina_blotch",
    ("apple", "Fruit rot (black / bitter rot)"): "apple_fruit_rot",
    ("apple", "Apple scab"): "apple_scab",
    ("guava", "Anthracnose"): "guava_anthracnose",
    ("guava", "Fruit fly damage"): "guava_fruit_fly",
    ("mango", "Alternaria black spot"): "mango_alternaria",
    ("mango", "Anthracnose"): "mango_anthracnose",
    ("mango", "Black mould rot (Aspergillus)"): "mango_black_mould_rot",
    ("mango", "Stem-end rot (Lasiodiplodia)"): "mango_stem_end_rot",
    ("pomegranate", "Alternaria"): "pomegranate_alternaria",
    ("pomegranate", "Anthracnose"): "pomegranate_anthracnose",
    ("pomegranate", "Bacterial Blight"): "pomegranate_bacterial_blight",
    ("pomegranate", "Cercospora"): "pomegranate_cercospora",
}
