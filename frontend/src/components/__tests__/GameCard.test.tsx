/** GameCard rendering tests: teams, win probabilities, badges, and links. */

import React from "react";
import { render, screen } from "@testing-library/react";
import GameCard from "../GameCard";
import { REGULAR_OCCASION } from "@/lib/occasion";
import type { GameSummary } from "@/lib/types";

// Mock Next.js Link, forwarding `prefetch` as a data attribute so tests
// can assert on it (the real Link strips it from the DOM).
jest.mock("next/link", () => {
  const MockLink = ({
    children,
    href,
    prefetch,
  }: {
    children: React.ReactNode;
    href: string;
    prefetch?: boolean;
  }) => (
    <a href={href} data-prefetch={String(prefetch)}>
      {children}
    </a>
  );
  MockLink.displayName = "MockLink";
  return MockLink;
});

describe("GameCard", () => {
  const baseGame: GameSummary = {
    game_id: "2026_01_KC_SF",
    kickoff: "2026-09-10T20:20:00Z",
    home: {
      abbr: "SF",
      name: "San Francisco 49ers",
      conference: "NFC",
    },
    away: {
      abbr: "KC",
      name: "Kansas City Chiefs",
      conference: "AFC",
    },
    is_primetime: false,
    status: "scheduled",
    has_prediction: true,
    market_home_prob: null,
    home_score: null,
    away_score: null,
    prediction_correct: null,
    ...REGULAR_OCCASION,
    is_neutral_site: false,
  };

  test("renders team abbreviations", () => {
    render(<GameCard game={baseGame} />);

    expect(screen.getByText("SF")).toBeInTheDocument();
    expect(screen.getByText("KC")).toBeInTheDocument();
  });

  test("renders team full names", () => {
    render(<GameCard game={baseGame} />);

    expect(screen.getByText("San Francisco 49ers")).toBeInTheDocument();
    expect(screen.getByText("Kansas City Chiefs")).toBeInTheDocument();
  });

  test("renders win probability when available", () => {
    const gameWithProb = {
      ...baseGame,
      home_win_prob: 0.62,
    };

    render(<GameCard game={gameWithProb} />);

    // 62% and 38% (1 - 0.62) should both be displayed
    expect(screen.getByText("62%")).toBeInTheDocument();
    expect(screen.getByText("38%")).toBeInTheDocument();
  });

  test("shows pending prediction badge when no prediction", () => {
    const gameNoPrediction = {
      ...baseGame,
      has_prediction: false,
    };

    render(<GameCard game={gameNoPrediction} />);
    expect(screen.getByText("Prediction pending")).toBeInTheDocument();
  });

  test("renders primetime indicator when is_primetime is true", () => {
    const primetimeGame = {
      ...baseGame,
      is_primetime: true,
    };

    render(<GameCard game={primetimeGame} />);
    expect(screen.getByText("Prime time")).toBeInTheDocument();
  });

  test("does not render primetime indicator when is_primetime is false", () => {
    render(<GameCard game={baseGame} />);
    expect(screen.queryByText("Prime time")).not.toBeInTheDocument();
  });

  test("links to correct matchup page", () => {
    render(<GameCard game={baseGame} />);

    const link = screen.getByRole("link");
    expect(link).toHaveAttribute("href", "/nfl/matchup/2026_01_KC_SF");
  });

  test("links to CFB matchup when sport is cfb", () => {
    render(<GameCard game={baseGame} sport="cfb" />);

    const link = screen.getByRole("link");
    expect(link).toHaveAttribute("href", "/cfb/matchup/2026_01_KC_SF");
  });

  test("does not prefetch (a slate renders many of these at once)", () => {
    render(<GameCard game={baseGame} />);
    expect(screen.getByRole("link")).toHaveAttribute("data-prefetch", "false");
  });

  test("renders TBD badge when kickoff is null", () => {
    const tbdGame = {
      ...baseGame,
      kickoff: null,
    };

    const { container } = render(<GameCard game={tbdGame} />);
    const tbdBadge = container.querySelector('span[class*="border-dashed"]');
    expect(tbdBadge).toBeInTheDocument();
    expect(tbdBadge?.textContent).toMatch(/TBD/);
  });

  test("renders kickoff time when available", () => {
    render(<GameCard game={baseGame} />);

    const gamecard = screen.getByRole("link");
    expect(gamecard.textContent).toMatch(/\d{1,2}:\d{2}\s(AM|PM)\sET/);
  });

  test("displays win probability bar when prediction available", () => {
    const gameWithProb = {
      ...baseGame,
      home_win_prob: 0.6,
    };

    const { container } = render(<GameCard game={gameWithProb} />);

    const progressBar = container.querySelector('[style*="width"]');
    expect(progressBar).toBeInTheDocument();
  });

  test("shows hatched pattern when no prediction", () => {
    const gameNoPrediction = {
      ...baseGame,
      has_prediction: false,
      home_win_prob: undefined,
    };

    const { container } = render(<GameCard game={gameNoPrediction} />);

    const hatch = container.querySelector(".hatch");
    expect(hatch).toBeInTheDocument();
  });

  test("handles missing optional fields gracefully", () => {
    const minimalGame = {
      game_id: "2026_01_TEST_GAME",
      kickoff: null,
      home: { abbr: "TST", name: "Test Home" },
      away: { abbr: "AWY", name: "Test Away" },
      is_primetime: false,
      status: "scheduled",
      has_prediction: true,
      market_home_prob: null,
      home_score: null,
      away_score: null,
      prediction_correct: null,
      ...REGULAR_OCCASION,
      is_neutral_site: false,
    };

    render(<GameCard game={minimalGame} />);

    expect(screen.getByText("Test Home")).toBeInTheDocument();
    expect(screen.getByText("Test Away")).toBeInTheDocument();
    expect(screen.getByText(/Time TBD|TBD/)).toBeInTheDocument();
  });

  test("correctly calculates away win probability as 1 - home_win_prob", () => {
    const gameWithProb = {
      ...baseGame,
      home_win_prob: 0.75,
    };

    render(<GameCard game={gameWithProb} />);

    expect(screen.getByText("75%")).toBeInTheDocument();
    expect(screen.getByText("25%")).toBeInTheDocument();
  });

  const finalGame = (correct: boolean | null) => ({
    ...baseGame,
    home_score: 27,
    away_score: 24,
    home_win_prob: correct === false ? 0.38 : 0.62,
    prediction_correct: correct,
  });

  test("final game shows both scores", () => {
    render(<GameCard game={finalGame(true)} />);
    expect(screen.getByText("27")).toBeInTheDocument();
    expect(screen.getByText("24")).toBeInTheDocument();
  });

  test("correct prediction shows a called-it badge", () => {
    render(<GameCard game={finalGame(true)} />);
    expect(screen.getByText(/called it/i)).toBeInTheDocument();
  });

  test("incorrect prediction shows a missed badge", () => {
    render(<GameCard game={finalGame(false)} />);
    expect(screen.getByText(/missed/i)).toBeInTheDocument();
  });

  test("final game with no prediction shows score but no verdict", () => {
    render(<GameCard game={{ ...finalGame(null), home_win_prob: undefined }} />);
    expect(screen.getByText("27")).toBeInTheDocument();
    expect(screen.queryByText(/called it|missed/i)).not.toBeInTheDocument();
  });

  test("final game with has_prediction false does not show 'Prediction pending'", () => {
    render(
      <GameCard
        game={{ ...finalGame(null), home_win_prob: undefined, has_prediction: false }}
      />
    );
    expect(screen.getByText("27")).toBeInTheDocument();
    expect(screen.queryByText(/prediction pending/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/called it|missed/i)).not.toBeInTheDocument();
  });

  describe("postseason occasion", () => {
    const cfp: GameSummary = {
      ...baseGame,
      home: { abbr: "ORE", name: "Oregon", rank: 3 },
      away: { abbr: "ND", name: "Notre Dame", rank: 7 },
      season_type: "postseason",
      round: "cfp_quarterfinal",
      event_name: "Rose Bowl, CFP Quarterfinal",
      home_seed: 4,
      away_seed: 5,
      is_neutral_site: true,
    };

    test("PS-F7: shows the event badge with the gold tint when event_name is set", () => {
      render(<GameCard game={cfp} sport="cfb" />);
      const badge = screen.getByText("Rose Bowl, CFP Quarterfinal");
      expect(badge.className).toMatch(/border-gold\b/);
      expect(badge.className).toMatch(/bg-gold\/10/);
    });

    test("PS-F7: a CFP seed shows as (5) in place of the AP rank", () => {
      render(<GameCard game={cfp} sport="cfb" />);
      expect(screen.getByText("(5)")).toBeInTheDocument();
      expect(screen.getByText("(4)")).toBeInTheDocument();
      expect(screen.queryByText("#7")).not.toBeInTheDocument();
      expect(screen.queryByText("#3")).not.toBeInTheDocument();
    });

    test("PS-F7: a bowl keeps the AP rank", () => {
      const bowl: GameSummary = {
        ...cfp,
        round: "bowl",
        event_name: "Duke's Mayo Bowl",
        home_seed: null,
        away_seed: null,
      };
      render(<GameCard game={bowl} sport="cfb" />);
      expect(screen.getByText("Duke's Mayo Bowl")).toBeInTheDocument();
      expect(screen.getByText("#7")).toBeInTheDocument();
      expect(screen.queryByText(/^\(\d+\)$/)).not.toBeInTheDocument();
    });

    test("PS-V3: a conference title game shows its event badge", () => {
      const title: GameSummary = {
        ...baseGame,
        round: "conf_championship",
        event_name: "SEC Championship",
      };
      render(<GameCard game={title} sport="cfb" />);
      expect(screen.getByText("SEC Championship")).toBeInTheDocument();
    });

    const longTitle: GameSummary = {
      ...baseGame,
      round: "conf_championship",
      event_name: "Edward Jones Big 12 Championship",
      is_primetime: true,
    };

    test("PS-F7: the event badge sits on its own line, apart from the kickoff time", () => {
      render(<GameCard game={longTitle} sport="cfb" />);
      const row = screen.getByText("Edward Jones Big 12 Championship").parentElement!;
      expect(row).not.toHaveTextContent("Prime time");
      expect(row).not.toHaveTextContent(/\d{1,2}:\d{2}/);
    });

    test("PS-F7: the event badge carries the full name as a tooltip", () => {
      render(<GameCard game={longTitle} sport="cfb" />);
      expect(screen.getByText("Edward Jones Big 12 Championship")).toHaveAttribute(
        "title",
        "Edward Jones Big 12 Championship"
      );
    });

    test("the kickoff time and prime time badge never wrap", () => {
      render(<GameCard game={longTitle} sport="cfb" />);
      expect(screen.getByText("Prime time").className).toMatch(/\bwhitespace-nowrap\b/);
      expect(screen.getByText(/\d{1,2}:\d{2}/).className).toMatch(/\bwhitespace-nowrap\b/);
    });

    test("the verdict and pending labels never wrap", () => {
      const { unmount } = render(
        <GameCard
          game={{ ...longTitle, status: "final", home_score: 31, away_score: 24, prediction_correct: true }}
          sport="cfb"
        />
      );
      expect(screen.getByText("Called it").className).toMatch(/\bwhitespace-nowrap\b/);
      unmount();
      render(<GameCard game={{ ...longTitle, has_prediction: false, home_win_prob: null }} sport="cfb" />);
      expect(screen.getByText("Prediction pending").className).toMatch(/\bwhitespace-nowrap\b/);
    });

    test("PS-F7: a regular game renders no event badge and no seed", () => {
      const { container } = render(
        <GameCard game={{ ...baseGame, home: { ...baseGame.home, rank: 2 } }} />
      );
      expect(container.querySelector('[class*="bg-gold/10"]')).not.toBeInTheDocument();
      expect(screen.getByText("#2")).toBeInTheDocument();
      expect(screen.queryByText(/^\(\d+\)$/)).not.toBeInTheDocument();
    });
  });

  test("verdict is not conveyed by color alone", () => {
    render(<GameCard game={finalGame(true)} />);
    // A screen reader user must get the verdict as text.
    expect(screen.getByText(/called it/i)).toBeInTheDocument();
  });
});
