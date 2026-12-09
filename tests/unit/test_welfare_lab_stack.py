import aws_cdk as cdk
from aws_cdk.assertions import Match, Template

from welfare_lab.welfare_lab_stack import WelfareLabStack


def template(stage: str) -> Template:
    app = cdk.App()
    return Template.from_stack(WelfareLabStack(app, f"WelfareLab-{stage}", stage=stage))


def test_coda_con_dlq_e_tre_tentativi():
    t = template("dev")
    t.has_resource_properties("AWS::SQS::Queue", {
        "VisibilityTimeout": 60,
        "RedrivePolicy": {"maxReceiveCount": 3, "deadLetterTargetArn": Match.any_value()},
    })


def test_consumer_con_batch_parziale():
    template("dev").has_resource_properties("AWS::Lambda::EventSourceMapping", {
        "FunctionResponseTypes": ["ReportBatchItemFailures"],
    })


def test_lambda_con_tracing():
    template("dev").all_resources_properties("AWS::Lambda::Function", {
        "TracingConfig": {"Mode": "Active"},
    })


def test_allarmi_slo_burn_rate():
    t = template("dev")
    t.resource_count_is("AWS::CloudWatch::CompositeAlarm", 2)
    t.has_resource_properties("AWS::CloudWatch::CompositeAlarm", {"AlarmName": "WelfareLab-dev-slo-page"})


def test_prod_conserva_i_dati():
    t = template("prod")
    t.has_resource("AWS::DynamoDB::GlobalTable", {"DeletionPolicy": "Retain"})
    t.has_resource_properties("AWS::DynamoDB::GlobalTable", {
        "Replicas": [Match.object_like({"DeletionProtectionEnabled": True})],
    })


def test_dev_si_elimina():
    template("dev").all_resources("AWS::DynamoDB::GlobalTable", {"DeletionPolicy": "Delete"})
