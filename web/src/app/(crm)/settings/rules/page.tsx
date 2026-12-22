import RulesView from "./RulesView";

// Signed-in pages load their data in the browser, so navigations into them are not expected to be instant.
export const instant = false;

export default function RulesPage() {
  return <RulesView />;
}
