import { Link } from "react-router";
import { Calm } from "../components/Boat";
import { useTitle } from "../title";

export default function NotFoundPage() {
  useTitle("No page here");
  return (
    <Calm title="Nothing but water out here">
      The address may be mistyped, or the market, wallet or move is not in this archive. Try the <Link to="/markets">list of markets</Link> or go back to the{" "}
      <Link to="/">front page</Link>.
    </Calm>
  );
}
