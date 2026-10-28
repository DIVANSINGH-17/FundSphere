# FundSphere AI service guide

Start with [main.py](main.py) to see the FastAPI routes. The service accepts requests from CoreBackend and exposes its health check at `GET /health`. Use the [root setup guide](../README.md#getting-started) to configure and run it.

## Grant discovery and recommendations

- [scraper/firecrawl_scraper.py](scraper/firecrawl_scraper.py) extracts grant information from agency pages. [scraper/smart_scheduler.py](scraper/smart_scheduler.py) coordinates scraping and refreshes.
- [rag/indexer.py](rag/indexer.py) indexes individual grants. Use [index_all_grants.py](index_all_grants.py) to backfill the index.
- [rag/routes.py](rag/routes.py) exposes recommendation routes. [rag/recommender.py](rag/recommender.py) coordinates retrieval and ranking using the researcher's profile. [rag/document_builder.py](rag/document_builder.py) prepares grant text for indexing, and [rag/springboot_client.py](rag/springboot_client.py) handles requests back to CoreBackend.

## Application and award workflows

- [proposal/review_routes.py](proposal/review_routes.py) exposes proposal review. [proposal/pdf_extractor.py](proposal/pdf_extractor.py) extracts PDF content, [proposal/review.py](proposal/review.py) coordinates review, and [proposal/analysis_cache.py](proposal/analysis_cache.py) caches analyses.
- [intake/routes.py](intake/routes.py) handles guideline intake. [workspace/routes.py](workspace/routes.py) supports the proposal workspace, and [award/routes.py](award/routes.py) supports award workflows.
- [llm/gateway.py](llm/gateway.py) centralizes model calls. [eval/run.py](eval/run.py) runs the recommendation benchmark with the cases and labels in [eval/](eval/).
