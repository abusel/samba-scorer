import { createBrowserRouter, Navigate } from "react-router";
import { RequireAuth } from "./RequireAuth";
import Deal from "./screens/game/Deal";
import { GameLayout } from "./screens/game/context";
import Results from "./screens/game/Results";
import HandPhotos from "./screens/score/HandPhotos";
import Perfect30 from "./screens/score/Perfect30";
import Questions from "./screens/score/Questions";
import TablePhotos from "./screens/score/TablePhotos";
import WentOut from "./screens/score/WentOut";
import { NewGameLayout } from "./screens/setup/draft";
import Team1 from "./screens/setup/Team1";
import Team2 from "./screens/setup/Team2";
import SignIn from "./screens/SignIn";
import Welcome from "./screens/Welcome";

export const router = createBrowserRouter([
  { path: "/sign-in", element: <SignIn /> },
  {
    element: <RequireAuth />,
    children: [
      { index: true, element: <Welcome /> },
      {
        path: "new",
        element: <NewGameLayout />,
        children: [
          { index: true, element: <Navigate to="team-1" replace /> },
          { path: "team-1", element: <Team1 /> },
          { path: "team-2", element: <Team2 /> },
        ],
      },
      {
        path: "games/:gameId",
        element: <GameLayout />,
        children: [
          { index: true, element: <Navigate to="deal" replace /> },
          { path: "deal", element: <Deal /> },
          { path: "score", element: <Navigate to="perfect-30" replace /> },
          { path: "score/perfect-30", element: <Perfect30 /> },
          { path: "score/went-out", element: <WentOut /> },
          { path: "score/hands", element: <HandPhotos /> },
          { path: "score/table", element: <TablePhotos /> },
          { path: "score/questions", element: <Questions /> },
          { path: "rounds/:roundNumber", element: <Results /> },
        ],
      },
    ],
  },
  { path: "*", element: <Navigate to="/" replace /> },
]);
