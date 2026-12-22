import ImportView from "./ImportView";

// Signed-in pages load their data in the browser, so navigations into them are not expected to be instant.
export const instant = false;

export default function ImportPage() {
  return <ImportView />;
}
