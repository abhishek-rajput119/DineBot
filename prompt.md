I am building a restaurant order management AI agent system using LangGraph.

I will explain you very clearly what I want and what is the architecture. I will also explain you the nodes, the state and the edges.
In the end I will give you test cases to simulate and to tell me whether they pass or not.

The rough plan is:
There will be a user. When the code runs the user will give an order. This will be taken as an input which I will type.
This order should go to the LLM. The order as of now should contain dish and the required quantity.
For simplicity purpose for now we will limit the order to one particular dish and whatever quantity the user wants.
The LLM will have to extract the order name and the quantity from the user input.
If the user input is unrelated to food ordering, the LLM should not process that and tell the user the same thing that is an AI agent of food ordering and not a general purpose LLM.

Once the LLM has order dish and quantity
it will send that to a node called order_confirm.
The task of this order confirm is to look at the menu (I will tell you the menu later in this prompt).
Then this node will decide one of 3 cases:
the order is available
the order is partially available means quantity is not sufficient
the order is not available at all (dish being not in the menu or 0 quantity available)
it will put this in the status of the state (I will tell you the exact content of the LangGraph state as well).

Once the LLM received this
if the status is confirmed (full available) it should call another node called cook.
if the status is partial or not available it should again prompt the user to decide.
the user can either place a new order or can confirm if he wants to go ahead with the partial order.

This order retries will be limited to 3 attempts meaning if after 3 attempts the user is not satisfied the system will come to the END node.

Now when the cook node is called
 there can be 2 cases
 either the cook is done then the status will be READY
 and if the cook fails (we can use a probability function). Give 40% chance of fail and 60% chance of success.

If the cook fails there should be 1 more attempt allowed for cook to succeed. If the cook fails even after these
then the LLM should issue an apology to the user and come to END state.

If the cook succeeds, the status will be READY
and the next node will be called which is serve.
Similar to cook this also has 2 cases
serve pass or serve fail
this also has 2 retry attempts
if the serve fails 2 times then the LLM should issue an apology to the user and come to END state.

If the serve succeeds the status should become COMPLETE the LLM should issue a message to the user saying your order is complete.
If serve fails then cook should be called one more time to retry.
Note that if cook has exhausted its retry attempts then it should not cook again and LLM should issue an apology and come to end state.

Now the state of LangGraph

There should be an annotated message by LLM and user.

There should be order details
dish name as str
required quantity as int
available quantity as string
order_confirm will write the available quantity by reading the menu
the LLM should get to know the order confirm status by reading the state.
if a dish is not available in the menu then order confirm should write 0 as available quantity.

Then there should be status
each node will update the status as specified in the above rules
then order retry attempts which are 3
cook retry attempts which are 2
serve retry attempts which are 2
each time a failure happens and a node is retrying it should decrement the counter
if any retry counter becomes 0 it means it is over. LLM should understand whether it has to give a retry or issue apology by reading this counter.
In the end there should be final result whether the order was completed or not.

Menu:
Burger 10
Pizza 20
Momos 4
Pasta 8
Sandwich 12
French Fries 15
Paneer Tikka 6
Spring Rolls 10
Noodles 7
Manchurian 5
Dosa 9
Idli 12
Samosa 20
Garlic Bread 8
Cold Coffee 10


Write the code and ask if there are any open questions from your side then ask.
I will give you some test scenarios to test later on. Code should be modular & readable and class based


Reference Code : 


load_dotenv()
my_api_key=os.getenv("GROQ_API_KEY")

if not my_api_key:
    raise ValueError("GROQ_API_KEY environment variable is not set.")

client=Groq(api_key=my_api_key)
groq_model="openai/gpt-oss-120b"

def ask_llm(user_prompt, context):
    sys_prompt = f"""Answer in one line only. Answer based on this context only. do not hallucinate. Context: {context}"""
    sys_msg = {"role": "system", "content": sys_prompt}
    user_msg = {"role": "user", "content": user_prompt}
    messages = [sys_msg, user_msg]

    response = client.chat.completions.create(
        model=groq_model,
        messages=messages,
        temperature=0
    )

    return response.choices[0].message.content


TESTCASES:

TC1
User orders crochet 4 pieces then user orders Paneer masala 1 plate then user orders litti-chokha 1 plate

TC2
User orders 15 idli then accepts the partial order cook fails , then fails again , serve successful 

TC3
Users order 2 plate noodles cook success then serve fails cook retries and got success serve success

TC4 
a user ask unrealted question then he places a order which is partial then he rejects the partial and wants to order again again he ordes a dish which is not avilabl expected. END due to order retry

TC5
user places a order which can be available cook makes it fails once cooks again cucess serve fails once cook retries success serve does success overall success

TC6
user orders partal doesn not want partial orders again fuylly available cooks kakes it fails makes again success serve fails cook retries success serve fails again cook does not retry ue to cook retru exhaist overall FAIl

