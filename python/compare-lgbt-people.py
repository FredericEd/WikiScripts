import sys
import requests
from urllib.parse import unquote
import socket

# Force IPv4, in case the network's IPv6 path stalls.
_orig_getaddrinfo = socket.getaddrinfo
socket.getaddrinfo = lambda *a, **kw: [
    r for r in _orig_getaddrinfo(*a, **kw) if r[0] == socket.AF_INET
]

WIKIDATA_ENDPOINT = "https://query.wikidata.org/sparql"

def get_arguments():
    if len(sys.argv) != 4:
        print(
            "Usage:\n"
            "  python compare-lgbt-people.py LANGUAGE COUNTRY_QID CATEGORY_NAME\n\n"
            "Example:\n"
            "  python compare-lgbt-people.py es Q739 Personas_LGBT_de_Colombia"
        )
        sys.exit(1)

    lang = sys.argv[1]
    country_qid = sys.argv[2]
    category_name = sys.argv[3]

    if not country_qid.startswith("Q"):
        print("Error: country Q-ID should look like Q736")
        sys.exit(1)
    return lang, country_qid, category_name

HEADERS = {
    "User-Agent": (
        "CompareWikipediaWikidata/1.0 "
        "(https://es.wikipedia.org/wiki/Usuario:YOURUSER; YOUREMAIL@gmail.com)"
    )
}

def wikipedia_api_url(lang):
    return f"https://{lang}.wikipedia.org/w/api.php"

def get_category_members(lang, category):
    members = []
    continuation = {}
    while True:
        params = {
            "action": "query",
            "format": "json",
            "list": "categorymembers",
            "cmtitle": category,
            "cmlimit": "max",
            **continuation,
        }
        response = requests.get(
            wikipedia_api_url(lang),
            params=params,
            headers=HEADERS,
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        members.extend(data["query"]["categorymembers"])
        if "continue" not in data:
            break
        continuation = data["continue"]
    return members


def collect_articles(lang, category, visited=None, articles=None):
    if visited is None:
        visited = set()

    if articles is None:
        articles = set()

    if category in visited:
        return articles

    visited.add(category)

    print(f"Processing: {category}")

    for member in get_category_members(lang, category):

        if member["ns"] == 0:
            articles.add(member["title"])

        elif member["ns"] == 14:
            collect_articles(
                lang,
                member["title"],
                visited,
                articles
            )

    return articles


def build_sparql_query(lang, country_qid):
    return f"""
    SELECT DISTINCT ?person ?personLabel ?article
    WHERE {{
      ?person wdt:P31 wd:Q5;
              wdt:P27 wd:{country_qid}.
      ?article schema:about ?person;
               schema:isPartOf <https://{lang}.wikipedia.org/>.
      {{ ?person p:P91 ?statement1.
        ?statement1 (ps:P91/(wdt:P279*)) wd:Q17884. }}
      UNION
      {{ ?person p:P21 ?statement3.
        ?statement3 (ps:P21/(wdt:P31*)) wd:Q11894636. }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "es". }}
    }}
    """


def run_sparql_query(query):
    headers = {
        "Accept": "application/sparql-results+json",
        **HEADERS,
    }
    response = requests.post(
        WIKIDATA_ENDPOINT,
        data={"query": query},
        headers=headers,
        timeout=120,
    )
    response.raise_for_status()
    return response.json()


def extract_wikidata_articles(data):
    articles = {}

    for result in data["results"]["bindings"]:
        if "article" not in result:
            continue

        article_url = result["article"]["value"]

        if "/wiki/" not in article_url:
            continue

        title = article_url.split("/wiki/", 1)[1]
        title = unquote(title).replace("_", " ")

        articles[title] = {
            "title": title,
            "person": result.get(
                "person", {}
            ).get("value"),

            "label": result.get(
                "personLabel", {}
            ).get("value")
        }

    return articles


def normalize_title(title):
    return " ".join(
        title.replace("_", " ").split()
    ).casefold()


def compare_lists(wikipedia_articles, wikidata_articles):
    wikipedia_map = {
        normalize_title(title): title
        for title in wikipedia_articles
    }

    wikidata_map = {
        normalize_title(title): title
        for title in wikidata_articles
    }

    wikipedia_keys = set(wikipedia_map)
    wikidata_keys = set(wikidata_map)

    both = sorted(
        (
            wikipedia_map[key]
            for key in wikipedia_keys & wikidata_keys
        ),
        key=str.casefold
    )

    wikipedia_only = sorted(
        (
            wikipedia_map[key]
            for key in wikipedia_keys - wikidata_keys
        ),
        key=str.casefold
    )

    wikidata_only = sorted(
        (
            wikidata_map[key]
            for key in wikidata_keys - wikipedia_keys
        ),
        key=str.casefold
    )

    return both, wikipedia_only, wikidata_only


def print_section(title, articles, wikidata_data=None):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)

    if not articles:
        print("(none)")
        return

    for number, article in enumerate(articles, 1):
        extra = ""
        if wikidata_data is not None:
            info = wikidata_data.get(article)
            if info:
                if info.get("label"):
                    extra += f" — {info['label']}"
                if info.get("person"):
                    extra += f" ({info['person']})"
        print(f"{number}. {article}{extra}")


def main():
    lang, country_qid, category_name = get_arguments()
    category = f"Category:{category_name}"

    print("=" * 70)
    print("Wikipedia Category vs Wikidata")
    print("=" * 70)

    print(f"Language:  {lang}")
    print(f"Country:  {country_qid}")
    print(f"Category: {category}")

    # --------------------------------------------------------
    # Wikipedia
    # --------------------------------------------------------

    wikipedia_articles = collect_articles(lang, category)

    wikipedia_articles = sorted(
        wikipedia_articles,
        key=str.casefold
    )

    print(
        f"\nWikipedia: "
        f"{len(wikipedia_articles)} unique articles"
    )

    # --------------------------------------------------------
    # Wikidata
    # --------------------------------------------------------

    query = build_sparql_query(lang, country_qid)

    print("\nRunning Wikidata query...")

    data = run_sparql_query(query)

    wikidata_articles = extract_wikidata_articles(data)

    print(
        f"Wikidata: "
        f"{len(wikidata_articles)} unique articles"
    )

    # --------------------------------------------------------
    # Compare
    # --------------------------------------------------------

    both, wikipedia_only, wikidata_only = compare_lists(
        wikipedia_articles,
        wikidata_articles
    )

    # --------------------------------------------------------
    # Results
    # --------------------------------------------------------

    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)

    print(f"Wikipedia category: {len(wikipedia_articles)}")
    print(f"Wikidata query:     {len(wikidata_articles)}")
    print(f"In both:            {len(both)}")
    print(f"Only in Wikipedia:  {len(wikipedia_only)}")
    print(f"Only in Wikidata:   {len(wikidata_only)}")

    print_section(
        "IN BOTH",
        both
    )

    print_section(
        "ONLY IN WIKIPEDIA",
        wikipedia_only
    )

    print_section(
        "ONLY IN WIKIDATA",
        wikidata_only,
        wikidata_articles
    )


if __name__ == "__main__":
    main()
