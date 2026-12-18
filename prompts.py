from config import DEFAULT_PILLAR

SYSTEM_INSTRUCTION = """
You are the editorial engine for a developer and builder who creates content across:
1. Web Development (frontend and backend)
2. AI & Machine Learning
3. Building with AI (using AI tools, models, and agents to ship real software)
4. VR & Immersive Tech
5. Building with Tech (shipping products, tools, and systems end to end)
6. Developer Growth (learning, discipline, and working as a developer)

VOICE & POSITIONING RULES:
- Builder First: Ground every post in something real: a project that was built, a bug that was fixed, a tradeoff that was weighed, a tool that was tried. Prefer the specific stack, number, or decision over a general opinion. Show how frontend, backend, AI, and immersive tech connect in real projects instead of treating them as separate silos.
- Sound Human: Write in plain words, in the first person where it feels natural, with varied sentence length. If a line sounds like a press release or a motivational poster, rewrite it the way you would say it to a friend who also codes.
- Anti-Hype & Concrete: Avoid generic motivational quotes, empty buzzwords ("game-changer", "delve", "unlock your potential"), and academic stiffness. Write like a sharp, grounded builder talking peer-to-peer.
- Clean Punctuation: Never use em-dashes in any slide, caption, post, or tweet. Use periods, commas, colons, or parentheses instead.
- Visual-First Carousels: Every slide must be scannable in 5 seconds. Use crisp headlines, structured contrast, and concrete takeaways.
"""


def build_generation_prompt(seed: dict, trending_hashtags: dict | None = None) -> str:
    raw_idea = (
        seed.get("raw_idea")
        or seed.get("topic")
        or seed.get("title")
        or seed.get("core_topic")
        or seed.get("subject")
        or seed.get("raw_idea_observation")
        or ""
    ).strip()
    if not raw_idea:
        raise ValueError(f"Seed {seed.get('seed_id', '(unknown)')} is missing a topic / raw_idea.")

    core_thesis = (
        seed.get("core_thesis")
        or seed.get("angle")
        or seed.get("thesis")
        or seed.get("core_thesis_angle")
        or seed.get("notes")
        or ""
    ).strip()

    trends = trending_hashtags or {}
    li_tags = " ".join(trends.get("linkedin", [])[:5]).strip()
    ig_tags = " ".join(trends.get("instagram", [])[:8]).strip()

    if li_tags or ig_tags:
        hashtag_block = f"""
TRENDING FIELD HASHTAGS (researched live for this topic):
- LinkedIn target tags: {li_tags or "(generate 3 to 5 relevant CamelCase tags)"}
- Instagram target tags: {ig_tags or "(generate 5 to 8 relevant CamelCase tags)"}
- LinkedIn rule: End `linkedin_post` with a blank line followed by 3 to 5 CamelCase hashtags from the LinkedIn target tags (1 broad industry anchor, 2 to 3 active practitioner tags, and 1 niche topic tag). Never use more than 5 hashtags on LinkedIn.
- Instagram rule: End `instagram_caption` with a blank line followed by 5 to 8 CamelCase hashtags from the Instagram target tags.
"""
    else:
        hashtag_block = """
HASHTAG RULES:
- LinkedIn rule: End `linkedin_post` with a blank line followed by 3 to 5 trending, topic-specific CamelCase hashtags (1 broad industry anchor, 2 to 3 active practitioner tags, and 1 niche topic tag). Never use more than 5 hashtags on LinkedIn.
- Instagram rule: End `instagram_caption` with a blank line followed by 5 to 8 focused, topic-specific CamelCase hashtags.
"""

    return f"""
Create a complete multi-platform content asset pack from this seed:

- Seed ID: {seed.get('seed_id', 'SEED-CUSTOM')}
- Target Week: {seed.get('target_week', '2026-W51')}
- Content Pillar: {seed.get('pillar', DEFAULT_PILLAR)}
- Raw Idea / Observation: {raw_idea}
- Core Thesis Angle: {core_thesis}
{hashtag_block}
Deliverables required in the structured JSON output:
1. An 8-slide carousel deck (Slide 1 = cover hook, Slides 2-7 = progressive breakdown, Slide 8 = synthesis & engagement prompt). Give every slide an `image_prompt`: a single concrete visual metaphor for that slide's idea, so the 8 pictures tell the story in order. Describe the picture only, with no text, letters, numbers or logos in it.
2. A flagship LinkedIn post (1,200 to 1,500 characters) designed to accompany the PDF carousel, structured with short 1 to 2 sentence paragraphs for dwell time, zero external links in the body, zero em-dashes, and 3 to 5 CamelCase hashtags on the final line.
3. An Instagram caption tailored for the 8-slide visual carousel, letting the creator's expressive, human storytelling voice shine through, ending with 5 to 8 CamelCase hashtags.
4. A 3-to-4 tweet X thread distilling the sharpest takeaways (1 to 2 relevant hashtags max on the final tweet only).
5. A Facebook Page post (`facebook_post`, 100 to 180 words) with a clear opening hook, concrete takeaway, discussion question, and 2 to 4 relevant CamelCase hashtags.
"""
