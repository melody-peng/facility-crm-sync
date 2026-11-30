"""Daily entry point: scrape website -> match against live CRM -> write pending proposals."""
import scrape
import match

if __name__ == "__main__":
    scrape.main()
    match.main()
