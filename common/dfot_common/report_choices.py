"""The choices offered on the investigation forms, shared by the web tier (to draw them) and the core tier (to check them).
Every list that says "option to add new" is a starting list: the reporter's own additions are kept with the report."""
GLOBE = "Hitchcock and Frankenstein's Globe"

EVIDENCE_CATEGORIES = ("Official record or document", "Official statement", "Interview or witness", "Data or statistics", "Academic study",
                       "Media report", "Photo, audio or video", "Legal filing", "Anonymous or leaked", "Other")
SOURCE_KINDS = (("book", "Book"), ("field", "Field source (interview, observation)"), ("journal", "Journal article"), ("digital", "Digital media"),
                ("corporate", "Corporate document"), ("industry", "Industry report"), ("other", "Other"))
PRIVACY_MODES = (("public", "Public: shown in full"), ("friendly", "Friendly: shown without names or links"), ("private", "Private: editors only"))
LIKERT = ((1, "Very weak"), (2, "Weak"), (3, "Moderate"), (4, "Strong"), (5, "Very strong"))
FINDING_VALIDITY = ("Confirmed by evidence", "Likely valid", "Uncertain", "Likely invalid", "Contradicted by evidence")

COMPETITORS = ("Local daily newspaper", "National broadcaster", "International wire service", "Online news site", "Community radio", "Government press office",
               "Social media accounts", "Independent bloggers and podcasts", "Rival investigative desk")
COMPARE_ITEMS = ("Sources used", "Timeline of events", "Numbers cited", "Headline framing", "Who is quoted", "Evidence shown", "Place and context", "Date of first report")
CONTRAST_ITEMS = ("Who is left out", "Claims they make that we do not", "Claims we make that they do not", "Tone and loaded words", "Conflicting numbers",
                  "Conflicting dates", "Missing right of reply", "A different conclusion")

IMPACT_PERSPECTIVES = ("Social", "Economic", "Political", "Legal", "Environmental", "Public health", "Psychological", "Cultural", "Security and safety", "Educational", "Ethical")
MEDIA_THEORIES = ("Agenda-setting", "Framing", "Gatekeeping", "Cultivation", "Uses and gratifications", "Spiral of silence", "Two-step flow",
                  "Media dependency", "Propaganda model", "Priming", "Social responsibility", "Moral panic")
CRISIS_THEORIES = ("Situational crisis communication (SCCT)", "Image repair", "Crisis life cycle", "Contingency theory", "Attribution theory", "Normal accident theory")
CRIM_THEORIES = ("Strain", "Social learning", "Labeling", "Routine activity", "Broken windows", "Rational choice", "Social disorganization",
                 "Deterrence (penology)", "Rehabilitation (penology)", "Incapacitation (penology)", "Retribution (penology)", "Restorative justice (penology)")

# discrete mathematics: argument forms, how they are checked, and what kind of validity is claimed
ARGUMENT_FORMS = ("Modus ponens", "Modus tollens", "Hypothetical syllogism", "Disjunctive syllogism", "Resolution", "Constructive dilemma", "Contrapositive",
                  "Proof by cases", "Proof by contradiction", "Conjunction", "Addition", "Biconditional elimination", "Direct proof", "Proof by counterexample",
                  "Mathematical induction", "Universal instantiation", "Existential generalisation", "Pigeonhole principle",
                  "Fallacy to test: affirming the consequent", "Fallacy to test: denying the antecedent")
REASONING_TYPES = ("Truth table (classical logic)", "Fuzzy logic (degrees of truth)", "Informal reasoning")
ARGUMENT_TYPES = ("Deductive", "Inductive", "Abductive (best explanation)", "Analogical", "Causal", "From authority or testimony", "Statistical generalisation")
VALIDITY_TYPES = ("Valid and sound", "Valid, premises not yet checked", "Invalid", "Strong and cogent", "Strong, premises not yet checked", "Weak")
FORMS = ("Statements", "Full report")

MAP_MODES = (("weight", "Weight of words (Shannon diversity)"), ("entities", "Entities: people, places, organisations"), ("characters", "Characters: people"), ("words", "My own words"))
MEDIA_URL_KINDS = (("image", "Image"), ("audio", "MP3 or sound"), ("video", "MP4 or video"))
DESKS = (GLOBE + " Desk", "World Desk", "Business Desk", "Sports Desk", "Tech Desk", "Culture Desk", "Opinion Desk", "Investigations Desk", "Data Desk", "Standards Desk")
STREAMS = (("auto", "Automatic estimate"), ("far_left", "Far left"), ("left", "Left"), ("centre", "Centre"), ("right", "Right"), ("far_right", "Far right"),
           ("none", "No political leaning"), ("hidden", "Hide the line"))
DEWEY_CLASSES = (("000", "000 Computer science, information and general works"), ("100", "100 Philosophy and psychology"), ("200", "200 Religion"),
                 ("300", "300 Social sciences"), ("400", "400 Language"), ("500", "500 Science"), ("600", "600 Technology"), ("700", "700 Arts and recreation"),
                 ("800", "800 Literature"), ("900", "900 History and geography"))
STAGES = (("first", "First pass"), ("second", "Second pass"), ("third", "Third pass"), ("conclusion", "Conclusion"))

# one-tap lines for the people who would otherwise type the same sentence again and again
COMMIT_PRESETS = {"first": ("Sources checked and the finding drafted", "Two independent sources agree", "An official record confirms the claim", "Evidence is thin: flagged for the editors"),
                  "second": ("Rewritten after comparing the competitors", "Added what rivals missed", "Tightened the wording and removed loaded language", "Checked every figure against its source"),
                  "third": ("Impact and theories applied", "Framed with the main media theory", "Added crisis and legal perspectives", "Summarised what the theories add"),
                  "conclusion": ("Argument checked and the conclusion drawn", "The conclusion follows from the evidence", "Scope set and media attached", "Formal check passed")}
HOLD_REASONS = ("Waiting for a second source", "Waiting for a legal check", "Waiting for the reporter's reply", "Waiting for a right of reply", "Scheduled for a later edition")
DECLINE_REASONS = ("Could not be confirmed by a second source", "Duplicate of another request", "Outside what this newsroom covers", "Not enough public interest")
CHANGE_NOTES = ("Add a second named source for the key claim.", "Reduce loaded language and absolutes.", "Offer the people named a right of reply and say so.", "Show the evidence behind every figure.",
                "Shorten and tighten the first paragraph.")
REJECT_NOTES = ("The key claim could not be verified after the source checks.", "Substantial overlap with another report without credit.", "The legal risk is too high to publish.",
                "The story is not ready and the reporter has not answered the editors' requests.")

# photo journalism: the album's choices. The vocabulary follows standard investigative practice: source tiers, fact / allegation / inference, confidence levels,
# conflict-of-interest flags and chain of custody.
PHOTO_PURPOSES = ("Document an event", "Show a person", "Show a place", "Evidence of an act", "Illustrate data or a document", "Portrait of a source", "Context and atmosphere")
PUBLISHER_KINDS = ("Taken by the reporter", "News outlet", "Wire agency", "Government release", "Company or NGO release", "Social media user", "Unknown")
RIGHTS = ("Own work", "Licensed", "Public domain or Creative Commons", "Permission requested", "Unknown: do not publish")
SOURCE_TIERS = ("Primary: taken by the reporter or an eyewitness", "Secondary: published by a news outlet or agency", "Tertiary: stock or a reproduction")
CLAIM_TYPES = ("Verified fact", "Attributed allegation", "Analytical inference")
VERIFICATION = ("Not checked yet", "Checked with an independent source", "Disputed")
COI_FLAGS = ("No stake known", "The publisher has a stake", "Unknown")
AUDIENCES = ("General public", "Local residents", "Affected families", "Policy makers", "Regulators", "Industry", "Researchers", "Donors and funders", "Other journalists")
CONFIDENCE = ("High", "Moderate", "Low")
PHOTO_LIMIT = 5
