# Third-Party Notices and Attribution

Market Lab AI incorporates and adapts workflow concepts, Indian market structure analysis,
and Smart Money Concepts (Order Blocks, Fair Value Gaps, BOS/CHoCH, Liquidity Sweeps)
from the following MIT-licensed upstream open-source repositories referenced in
`MARKET_LAB_AI_PROJECT_SPEC.md`:

1. **Market Lab** (`heysanjeevv/market-lab`)
   - Repository: https://github.com/heysanjeevv/market-lab
   - License: MIT
   - Adapted concepts: Indian NSE F&O universe structure, Smart Money Concepts (`sm/smc.py`, `sm/structure.py`), sector relative performance, and swing strategy lab concepts.

2. **Day Trader Skill** (`Jakeschincariol/day-trader-skill`)
   - Repository: https://github.com/Jakeschincariol/day-trader-skill
   - License: MIT
   - Adapted concepts: Modular multi-agent trading desk workflow (`scanner -> news/context -> entry -> exit -> replay/timemachine -> budget -> risk -> paper broker -> alerts`) adapted strictly to NSE/BSE rules, IST calendar, and Indian statutory costs.
