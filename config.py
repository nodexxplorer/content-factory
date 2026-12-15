"""Who this content factory is for, and what it posts about.

Edit this file to change the author identity or the content pillars. Everything
else (prompts, rotation, hashtags, slides) reads from here.
"""

# Used when the AUTHOR_NAME / AUTHOR_HANDLE environment variables are not set.
AUTHOR_NAME = "Fortune Divinewill"
AUTHOR_HANDLE = "@nodexxplorer"

# Short line shown on the last carousel slide, next to the profile photo.
AUTHOR_TAGLINE = "Web Dev · AI · VR · Building with Tech"

# Posts rotate through these in order, so the feed never repeats one topic area
# back to back.
PILLAR_ROTATION_ORDER = [
    "Web Development",
    "AI & Machine Learning",
    "Building with AI",
    "VR & Immersive Tech",
    "Building with Tech",
    "Developer Growth",
]

# Used when a sheet row or seed has no pillar filled in.
DEFAULT_PILLAR = "AI & Machine Learning"

PILLAR_DEFAULT_HASHTAGS = {
    "Web Development": ["#WebDevelopment", "#Frontend", "#Backend", "#FullStack", "#JavaScript"],
    "AI & Machine Learning": ["#AI", "#MachineLearning", "#DeepLearning", "#LLM", "#DataScience"],
    "Building with AI": ["#BuildWithAI", "#AIEngineering", "#AIAgents", "#GenAI", "#PromptEngineering"],
    "VR & Immersive Tech": ["#VirtualReality", "#VR", "#XR", "#WebXR", "#ImmersiveTech"],
    "Building with Tech": ["#BuildInPublic", "#SoftwareEngineering", "#SideProjects", "#Developer", "#Tech"],
    "Developer Growth": ["#DeveloperLife", "#CareerGrowth", "#LearnInPublic", "#TechCareers", "#Productivity"],
}

# Used when a pillar has no entry above.
FALLBACK_HASHTAGS = ["#WebDevelopment", "#AI", "#SoftwareEngineering", "#BuildInPublic"]
