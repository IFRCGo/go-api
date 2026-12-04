# Testing

## Running tests

Run tests using `docker compose run --rm test`

The above command runs the tests defined in the `tests.py` and `test_*.py`
files with pytest.

To run a single file or test, pass it to pytest:
`docker compose run --rm serve pytest deployments/tests.py -k TestProjectAPI`

## How to write a test case?

Write tests in the `tests.py` file under each django app.

First, create a factory for each model in the app. A model's factory can be used
to create multiple instances of the model.

For example, we define a simple model,

```python
class ExampleModel(models.Model):
    name = models.TextField(verbose_name=_('name'))
    age = models.IntegerField(verbose_name=_('age'))
```

### How to create a factory?

To test API endpoints which depend on `ExampleModel`, we first create a factory
using a handy library called
[factory_boy](https://factoryboy.readthedocs.io/en/latest/). `ExampleFactory` is
defined as,

```python
class ExampleFactory(factory.django.DjangoModelFactory):
    name = 'Example Instance'
    age = 42
```

A good factory covers all possible values accepted by the model. To achieve
sufficient randomness, we use
[fuzzy](https://factoryboy.readthedocs.io/en/latest/fuzzy.html) attributes that
generate random values for each instance of `ExampleModel` created by
`ExampleFactory`.

```python
class ExampleFactory(factory.django.DjangoModelFactory):
    name = fuzzy.FuzzyText(length=10, prefix='example-')
    age = fuzzy.FuzzyInteger(0)
```

Now we are ready to write test cases for API endpoints involving `ExampleModel`.

A real-world factory is
[`ProjectFactory`](./deployments/factories/project.py) which is used to
create instances of the [`Project`](./deployments/models.py) model.

### Test case for `list` API

For `list` test cases we make a `GET` request,

```python
class TestExampleAPI(APITestCase):
    def test_example_list(self):
        # submit list request
        response = self.client.get("/api/v2/example/")

        # check response
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["count"], 0)
```

The `test_example_list` test case calls the `GET /api/v2/example/` endpoint. It
checks the response status code and the parts of the response body that matter
for the behaviour under test. Avoid asserting every field, so tests do not break
on unrelated serializer changes.

By default, the test run starts with an empty database. So `test_example_list`
will always return an empty list.

To check for a response with a non-empty list response, first populate the
database with an instance of `ExampleModel`. Call the
[`create`](https://factoryboy.readthedocs.io/en/latest/reference.html#factory.create)
function on `ExampleFactory` to create an instance of `ExampleModel`,

```python
def test_example_list_one(self):
    # create instance
    example = ExampleFactory.create()

    # submit list request
    response = self.client.get("/api/v2/example/")

    # check response
    self.assertEqual(response.status_code, 200)
    self.assertEqual(response.json()["count"], 1)
    self.assertEqual(response.json()["results"][0]["id"], example.id)
```

To create multiple instances, call the
[`create_batch`](https://factoryboy.readthedocs.io/en/latest/reference.html#factory.create_batch)
function.

### Test case for `create` API with authentication

We create an instance of `ExampleModel` to submit to the `POST` endpoint,

`create` endpoints require user authentication. Use the `authenticate` helper
from [`main/test_case.py`](./main/test_case.py), which sets a token for the
given user.

```python
def test_example_create(self):
    # create instance
    new_name = "Mock Example for Create API Test"
    new_example = ExampleFactory.stub(name=new_name)

    # authenticate
    new_user = UserFactory.create()
    self.authenticate(new_user)

    # submit create request
    response = self.client.post("/api/v2/example/", new_example, format="json")

    # check response
    self.assertEqual(response.status_code, 201)
    self.assertEqual(response.json()["name"], new_name)
    self.assertTrue(ExampleModel.objects.get(name=new_name))
```

The `test_example_create` test case calls the `POST /api/v2/example/` endpoint
with a request body. It also uses `assertTrue` to check if the `ExampleModel`
object is created as a result of the POST request.

Using methods used in the above examples, test cases can be written for
`update`, `read` and `delete` endpoints.

A real-world example is [`TestProjectAPI`](./deployments/tests.py).

## Test Coverage

Run `docker compose run --rm coverage_report` to view a report of the lines of
code executed to run the tests.

For a line-by-line coverage report run `docker compose run --rm coverage_html`
and view `htmlcov/index.html` in a browser.

## References

1. https://medium.com/analytics-vidhya/factoryboy-usage-cd0398fd11d2
