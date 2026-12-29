import React from "react";
import { Button, Card } from "../ui";
import { CheckCircleIcon } from "./Icons";

interface CompletionScreenProps {
  summary: string;
  onAskSomethingElse: () => void;
  onFinish: () => void;
}

export const CompletionScreen: React.FC<CompletionScreenProps> = ({
  summary,
  onAskSomethingElse,
  onFinish,
}) => (
  <Card
    as="section"
    variant="default"
    radius="xl"
    padding="lg"
    className="status-screen status-screen-success"
    role="status"
    data-testid="completion-screen"
  >
    <div className="status-icon-circle is-success" aria-hidden="true">
      <CheckCircleIcon size={34} />
    </div>
    <h2 className="status-screen-title">All done!</h2>
    <p className="status-screen-body">{summary}</p>
    <div className="status-screen-actions">
      <Button variant="primary" size="lg" onClick={onAskSomethingElse}>
        Ask something else
      </Button>
      <Button variant="secondary" size="lg" onClick={onFinish}>
        Finish
      </Button>
    </div>
  </Card>
);
