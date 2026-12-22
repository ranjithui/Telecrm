import ProjectsView from "./ProjectsView";

// Signed-in pages load their data in the browser, so navigations into them are not expected to be instant.
export const instant = false;

export default function ProjectsPage() {
  return <ProjectsView />;
}
